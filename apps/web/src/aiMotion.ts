import type { EditAgentTimeline, InventoryItem } from './api'
import type { ProductionProgress } from './productionStages'

/** How the AI is doing right now, from its last sign of life: it moves the picture and lights the green behind it. */
export type Tempo = 'working' | 'thinking' | 'quiet'

// How long the AI may stay quiet before the page says so. Thinking through a hard step takes minutes.
export const THINKING_SECONDS = 90
export const QUIET_SECONDS = 8 * 60

export function lastSign(progress: Pick<ProductionProgress, 'ai_output_at' | 'updated_at' | 'started_at' | 'own_work'> | null | undefined): number | null {
  const times = [progress?.ai_output_at, progress?.own_work?.at, progress?.updated_at, progress?.started_at].map((value) => value ? new Date(value).getTime() : NaN).filter((value) => !Number.isNaN(value))
  return times.length ? Math.max(...times) : null
}

export function tempoAt(last: number | null, now: number): Tempo {
  const seconds = last === null ? 0 : (now - last) / 1000
  return seconds < THINKING_SECONDS ? 'working' : seconds < QUIET_SECONDS ? 'thinking' : 'quiet'
}

/** One picture of the footage: a clip at a moment in it. */
export type Moment = { key: string; name: string; src: string }

export const stillUrl = (projectId: string, versionId: string, at: number, width: 240 | 960) =>
  `/api/projects/${encodeURIComponent(projectId)}/media/${encodeURIComponent(versionId)}/still?at=${at.toFixed(1)}&w=${width}`
export const mediaUrl = (projectId: string, versionId: string) => `/api/projects/${encodeURIComponent(projectId)}/media/${encodeURIComponent(versionId)}`

// Moments this far apart in a clip look different enough to be two pictures.
const APART_SECONDS = 2.5
const MOST_PER_CLIP = 6
const MOST_MOMENTS = 400

/** Every picture the footage has to show while there is no film yet, each once: first one of every clip, then
 * another moment of the longer ones. Clips that lie side by side in the folder look alike, so the order strides over them. */
export function footageMoments(projectId: string, items: InventoryItem[]): { clips: number; moments: Moment[] } {
  const usable = items.filter((item) => item.version_id && item.status === 'usable' && (item.kind === 'video' || item.kind === 'image'))
  const clips = usable.map((item) => {
    const seconds = item.kind === 'video' ? Number(item.probe?.duration_seconds) : 0
    const length = Number.isFinite(seconds) ? Math.max(0, seconds) : 0
    return { item, length, count: Math.min(MOST_PER_CLIP, Math.max(1, Math.floor(length / APART_SECONDS))) }
  })
  const order = strided(clips.length).map((index) => clips[index])
  const moments: Moment[] = []
  for (let round = 0; round < MOST_PER_CLIP; round += 1) for (const { item, length, count } of order) {
    if (round >= count || moments.length >= MOST_MOMENTS) continue
    const at = length * (round + .5) / count
    moments.push({ key: `${item.version_id}:${round}`, name: item.display_name, src: stillUrl(projectId, item.version_id!, at, 960) })
  }
  return { clips: clips.length, moments }
}

function strided(count: number): number[] {
  if (count < 4) return Array.from({ length: count }, (_, index) => index)
  const common = (a: number, b: number): number => b ? common(b, a % b) : a
  let step = Math.max(2, Math.round(count * .382))
  while (common(step, count) !== 1) step += 1
  return Array.from({ length: count }, (_, index) => index * step % count)
}

/** Seconds each picture stays, so they last about as long as the AI usually needs before its first cut. */
export function momentSeconds(count: number): number {
  return Math.min(20, Math.max(8, 13 * 60 / Math.max(1, count)))
}

/** A shot of the cut as its footage shows it. `key` is the same for the same part of the same clip, wherever it lies, also in a film
 * made whole, whose every version is a file of its own (same: what its shots show). */
export type CutShot = { id: string; key: string; versionId: string; from: number; length: number; start: number; end: number; focus: { x: number; y: number } }

export function shotsOf(timeline: EditAgentTimeline, same: Record<string, string> = {}): CutShot[] {
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  return timeline.tracks.filter((track) => track.kind === 'video').flatMap((track) => track.items).flatMap((item) => {
    const source = item.source
    if (item.kind !== 'media' || !source) return []
    const unit = source.time_base.num / source.time_base.den
    const from = Number(source.start_pts) * unit
    if (!Number.isFinite(from)) return []
    const frame = item.effects?.find((effect) => effect.effect_id === 'video.reframe')?.parameters ?? {}
    const part = (value: unknown) => Math.min(1, Math.max(0, typeof value === 'number' ? value : .5))
    return [{ id: item.item_id, key: same[item.item_id] ?? `${source.version_id}:${Math.round(from)}`, versionId: source.version_id, from,
      length: Math.max(1 / fps, (Number(source.end_pts) - Number(source.start_pts)) * unit), start: item.start_frame, end: item.start_frame + item.duration_frames,
      focus: { x: part(frame.x), y: part(frame.y) } }]
  }).sort((a, b) => a.start - b.start)
}

/** A film made whole is one file: what it shows at this frame, as a still to stand in until the file plays. */
export function standIn(projectId: string, timeline: EditAgentTimeline, frame: number): string | null {
  const fps = timeline.frame_rate.num / timeline.frame_rate.den, at = shotsOf(timeline).find((shot) => shot.start <= frame && frame < shot.end)
  return at ? stillUrl(projectId, at.versionId, at.from + (frame - at.start) / fps, 960) : null
}

/** The first shot of the cut nobody has been shown yet; none once every one had its turn, and then nothing plays again. */
export function nextUnseen(shots: CutShot[], seen: ReadonlySet<string>): CutShot | null {
  return shots.find((shot) => !seen.has(shot.key)) ?? null
}

/** Small stills for the shots on the timeline while there is no film to cut them from. */
export function shotStills(projectId: string, timeline: EditAgentTimeline): Record<string, string> {
  return Object.fromEntries(shotsOf(timeline).map((shot) => [shot.id, stillUrl(projectId, shot.versionId, shot.from + shot.length / 2, 240)]))
}

/** What each shot shows, by its id, so that one is known again in the film's next version, where it has another id. A shot that shows
 * only its footage so far is the one it becomes. film: what the film is called, since every film has a first clip. */
export function shownBy(film: string, timeline: EditAgentTimeline, same?: Record<string, string>): Record<string, string> {
  return Object.fromEntries(shotsOf(timeline, same).map((shot) => [shot.id, `${film} ${shot.key.replace(/\+$/, '')}`]))
}

/** The shots in the order their stills are cut: those that have none yet first. */
export function missingFirst<T extends { id: string; key?: string }>(shots: readonly T[], there: Record<string, string>): T[] {
  const has = (shot: T) => Boolean(there[shot.id] ?? (shot.key && there[shot.key]))
  return [...shots.filter((shot) => !has(shot)), ...shots.filter(has)]
}

const MOST_STILLS = 600
/** The stills that are kept, with new ones. over: all of a version are there, and where there are very many the others can go. */
export const withStills = (kept: Record<string, string>, found: Record<string, string>, over: boolean): Record<string, string> =>
  over && Object.keys(kept).length > MOST_STILLS ? found : { ...kept, ...found }

const ROW_OF_STAGE: Record<string, number> = { understand: 0, sources: 0, music: 1, edit: 2, graphics: 2, render: 3, review: 3 }
export type WorkBlock = { key: string; row: number; stage: string; label: string; from: number; to: number; open: boolean }

/** What the AI has really done since it started, as blocks along the time it took, from 0 to 1. Nothing is guessed:
 * a move with no known step is left out, and only its latest one (and a song search still going on) is open. */
export function workBlocks(progress: ProductionProgress | null | undefined, now: number): WorkBlock[] {
  const moves = progress?.activity ?? []
  const began = new Date(progress?.started_at ?? moves[0]?.created_at ?? NaN).getTime()
  if (Number.isNaN(began)) return []
  const span = Math.max(30_000, (now - began) * 1.04)
  const place = (at: number) => Math.min(1, Math.max(0, (at - began) / span))
  const searching = progress?.music_search === true
  const song = searching ? moves.findLastIndex((move) => move.stage === 'music') : -1
  return moves.flatMap((move, index) => {
    const row = move.stage ? ROW_OF_STAGE[move.stage] : undefined
    if (row === undefined) return []
    const open = index === moves.length - 1 || index === song
    const next = moves[index + 1]
    // The AI is at a move until its next one begins.
    const to = open ? now : new Date(next.since ?? next.created_at).getTime()
    const from = new Date(move.since ?? move.created_at).getTime()
    return [{ key: `${move.since ?? move.sequence}:${move.label}`, row, stage: move.stage!, label: move.label, from: place(from), to: Math.max(place(from), place(to)), open }]
  })
}
