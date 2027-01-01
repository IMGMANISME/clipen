import { useEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { getEarlierFilm, getEarlierVersion, makeEarlierFilm } from './api'
import { keepAsking } from './keepAsking'
import type { EarlierVersion, FilmVersion } from './api'
import { t } from './i18n'
import { PlayerBar } from './PlayerBar'
import { joinsOf } from './joinEdit'
import { lanes } from './componentEdit'
import { when } from './reviewModel'
import { ReviewTimeline } from './ReviewTimeline'

/** An earlier version being looked at: its picture and its timeline go together, and neither changes the film there is now. */
export function useEarlierFilm(csrf: string, projectId: string, runId: string, version: FilmVersion | null) {
  const player = useRef<HTMLVideoElement>(null)
  const [now, setNow] = useState(0)
  const [paused, setPaused] = useState(true)
  const [got, setGot] = useState<{ of: string; is: EarlierVersion | null } | null>(null)
  const id = version?.revision_id ?? null
  useEffect(() => {
    setNow(0); setPaused(true)
    if (!id) return
    let disposed = false
    getEarlierVersion(projectId, runId, id).then((is) => { if (!disposed) setGot({ of: id, is }) }, () => { if (!disposed) setGot({ of: id, is: null }) })
    return () => { disposed = true }
  }, [projectId, runId, id])
  // One whose film was let go of to make room is made again first.
  const [made, setMade] = useState<{ of: string; url: string | null; progress: number; failed: string | null } | null>(null)
  const away = Boolean(version && !version.preview_url)
  useEffect(() => {
    if (!id || !away) return
    let disposed = false, timer = 0, there = false
    const told = (is: { state: string; progress: number; preview_url: string | null; message?: string }) => {
      if (disposed) return
      there = is.state === 'ready'
      setMade({ of: id, url: is.preview_url, progress: is.progress, failed: is.state === 'failed' ? is.message ?? t('做不出來。毛片可能不在原來的地方。', 'It could not be made. Its footage may not be where it was.') : null })
      if (is.state === 'making') timer = window.setTimeout(() => { keepAsking(() => getEarlierFilm(projectId, runId, id)).then(told, lost) }, 800)
    }
    const lost = (error: unknown) => { if (!disposed) setMade({ of: id, url: null, progress: 0, failed: error instanceof Error ? error.message : String(error) }) }
    makeEarlierFilm(csrf, projectId, runId, id).then(told, lost)
    return () => { disposed = true; window.clearTimeout(timer); if (!there) void makeEarlierFilm(csrf, projectId, runId, id, true).catch(() => undefined) }
  }, [csrf, projectId, runId, id, away])
  if (!version) return null
  const again = made?.of === id ? made : null
  const url = version.preview_url ?? again?.url ?? null
  const is = got?.of === id ? got.is : null, rate = is?.revision.timeline.frame_rate, fps = rate ? rate.num / rate.den : 30
  const seconds = is ? is.revision.timeline.duration_frames / fps : version.duration_seconds ?? 0
  const seek = (at: number) => { const to = Math.max(0, Math.min(at, seconds)); setNow(to); if (player.current) player.current.currentTime = to }
  return {
    version, url, making: url ? null : { progress: again?.progress ?? 0, failed: again?.failed ?? null }, is, failed: got?.of === id && !got.is, player, now, setNow, paused, setPaused, fps, seconds, seek,
    toggle: () => { const film = player.current; if (film) void (film.paused ? film.play().catch(() => undefined) : film.pause()) },
    step: (by: number) => { player.current?.pause(); seek(Math.min(Math.round(((player.current?.currentTime ?? now) + by) * fps) / fps, seconds - 1 / fps)) },
  }
}
export type EarlierFilm = NonNullable<ReturnType<typeof useEarlierFilm>>

export function EarlierPicture({ film }: { film: EarlierFilm }) {
  const { version } = film
  if (film.making) return <div className="earlier-making" role="status">{film.making.failed ?? <>
    <span>{t('正在重做這一版', 'Making this version again')}</span><progress max={1} value={film.making.progress || undefined} /><em>{Math.round(film.making.progress * 100)}%</em></>}</div>
  return <video ref={film.player} key={film.url} autoPlay preload="auto" src={film.url ?? undefined} aria-label={t(`${when(version.created_at)} 的影片`, `The film from ${when(version.created_at)}`)}
      onClick={film.toggle} onTimeUpdate={(e) => film.setNow(e.currentTarget.currentTime)} onSeeked={(e) => film.setNow(e.currentTarget.currentTime)}
      onPlay={() => film.setPaused(false)} onPause={() => film.setPaused(true)} onEnded={() => film.setPaused(true)} />
}

/** The player the film always has, for this one. */
export function EarlierControls({ film, stage }: { film: EarlierFilm; stage: RefObject<HTMLElement | null> }) {
  return <PlayerBar player={film.player} film={film.version.revision_id} stage={stage} now={film.now} seconds={film.seconds} fps={film.fps} paused={film.paused} onSeek={film.seek} onStep={(frames) => film.step(frames / film.fps)} disabled={Boolean(film.making)} />
}

/** Its timeline: it can be moved through and looked at, and that is all. */
export function EarlierTimeline({ film }: { film: EarlierFilm }) {
  const { is } = film
  if (!is) return <div className="nle"><p className="nle-away" role="status">{film.failed ? t('時間軸讀不到，只能看片', 'The timeline cannot be read; watch only') : t('正在讀取這一版的時間軸…', 'Reading the timeline of this version…')}</p></div>
  const { timeline } = is.revision, known = new Set([...is.components, ...is.paintings])
  return <ReviewTimeline key={is.revision.revision_id} timed asWas timeline={timeline} now={film.now} notes={[]} video={film.url} onSeek={film.seek}
    elements={is.in_the_picture} edits={is.film_changed} joins={is.in_the_picture.length ? [] : joinsOf(timeline)} paintings={is.paintings}
    hidden={lanes(timeline).flatMap((track) => track.items).filter((item) => !known.has(item.item_id)).map((item) => item.item_id)} />
}
