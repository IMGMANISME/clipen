import { useEffect, useRef, useState } from 'react'
import { getDrafting, getProductionReplay } from './api'
import type { Drafting, EditAgentTimeline, ReplayStep } from './api'

/** What the review page shows while the AI edits: its latest cut, what that step changed, and where. */
export type AiLive = { timeline: EditAgentTimeline | null; revisionId: string | null; changed: string[]
  /** What this step added rather than changed, drawn onto the timeline as it appears. */
  fresh: string[]
  /** The version before this step, so the picture can show what changed being drawn over it. */
  before: { revisionId: string; timeline: EditAgentTimeline } | null
  /** Whether the step drew a graphic or caption (built up over the picture) or changed the cut (a cut to the new shot). */
  graphic: boolean
  /** Where the step changed the film: seconds for the playhead, and a frame inside the changed item to show. */
  focus: number | null; frame: number | null; summary: string; step: number
  same?: Record<string, string> }

const POLL_MS = 2000
// Long enough to watch a graphic being drawn in; a backlog plays faster so the view never falls far behind the AI.
const STEP_MS = 1800
const MIN_STEP_MS = 180
// Steps already saved when the page opens are not replayed: the last of them is only the cut the view
// starts from, so a new round never opens on the change that ended the round before.
const BEYOND = Number.MAX_SAFE_INTEGER

/** Every item of a cut with a fingerprint of its shape, so two steps can be compared. A shot of a film made whole goes by what it
 * shows, since it has another id in every version. */
function shapes({ timeline, same = {} }: ReplayStep) {
  const result = new Map<string, { id: string; start: number; length: number; shape: string }>()
  for (const track of timeline.tracks) for (const item of track.items) {
    const is = same[item.item_id]
    let key = is ?? item.item_id
    while (is && result.has(key)) key += '\''
    result.set(key, { id: item.item_id, start: item.start_frame, length: item.duration_frames, shape: is ? `${item.duration_frames}` : JSON.stringify(item) })
  }
  return result
}

/** Follow the AI's saved steps one at a time while it edits; every step already saved a revision, so nothing extra is asked of it. */
export function useAiLive(projectId: string, runId: string, enabled: boolean): AiLive | null {
  const [steps, setSteps] = useState<ReplayStep[]>([])
  const [shown, setShown] = useState(-1)
  const [since, setSince] = useState<number | null>(null)
  const fetched = useRef<number | null>(null)

  useEffect(() => {
    if (!enabled) { setSteps([]); setShown(-1); setSince(null); fetched.current = null; return }
    let cancelled = false
    let timer = 0
    async function read() {
      try {
        if (fetched.current === null) {
          // Ask past the end once to learn where the AI is, then read only its last step, as the starting cut.
          const { latest } = await getProductionReplay(projectId, runId, BEYOND)
          if (cancelled) return
          fetched.current = Math.max(-1, latest - 1)
          setSince(latest)
        }
        const page = await getProductionReplay(projectId, runId, fetched.current)
        if (cancelled) return
        if (page.steps.length) {
          fetched.current = page.steps[page.steps.length - 1].ordinal
          setSteps((previous) => [...previous, ...page.steps])
        }
        timer = window.setTimeout(read, fetched.current < page.latest ? 0 : POLL_MS)
      } catch {
        // A missed read is retried; the view simply waits.
        if (!cancelled) timer = window.setTimeout(read, POLL_MS)
      }
    }
    void read()
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [enabled, projectId, runId])

  useEffect(() => {
    if (shown >= steps.length - 1) return
    const backlog = steps.length - 1 - shown
    const timer = window.setTimeout(() => setShown((value) => value + 1), shown < 0 ? 0 : Math.max(MIN_STEP_MS, STEP_MS - backlog * 60))
    return () => window.clearTimeout(timer)
  }, [shown, steps.length])

  if (!enabled) return null
  const step = shown >= 0 ? steps[shown] : null
  if (!step) return { timeline: null, revisionId: null, changed: [], fresh: [], before: null, graphic: false, focus: null, frame: null, summary: '', step: -1 }
  // The cut as it stood when watching began: shown as it is, with nothing drawn and nothing said about it.
  if (since !== null && step.ordinal <= since) return { timeline: step.timeline, revisionId: step.revision_id, changed: [], fresh: [], before: null, graphic: false, focus: null, frame: null, summary: '', step: step.ordinal, same: step.same }
  const now = shapes(step)
  const before = shown > 0 ? shapes(steps[shown - 1]) : null
  const different = before ? [...now].filter(([id, item]) => before.get(id)?.shape !== item.shape).sort((a, b) => a[1].start - b[1].start) : []
  const changed = different.map(([, item]) => item.id)
  const fps = step.timeline.frame_rate.num / step.timeline.frame_rate.den
  // Something removed is gone from the cut; the AI is then working on the shot that was under it.
  const removed = before && !changed.length ? [...before].filter(([id]) => !now.has(id)).sort((a, b) => a[1].start - b[1].start)[0]?.[1] : undefined
  const under = removed ? step.timeline.tracks.filter((track) => track.kind === 'video').flatMap((track) => track.items)
    .find((item) => item.start_frame <= removed.start && removed.start < item.start_frame + item.duration_frames) : undefined
  if (under) changed.push(under.item_id)
  const first = removed ?? (different.length ? different[0][1] : null)
  // A third of the way into what changed: past any fade-in, while it is still on screen.
  const frame = first === null ? null : Math.min(step.timeline.duration_frames - 1, first.start + Math.floor(first.length / 3))
  const fresh = before ? different.filter(([key]) => !before.has(key)).map(([, item]) => item.id) : []
  const graphics = new Set(step.timeline.tracks.filter((track) => track.kind !== 'video' && track.kind !== 'audio').flatMap((track) => track.items.map((item) => item.item_id)))
  const previous = shown > 0 ? steps[shown - 1] : null
  return { timeline: step.timeline, revisionId: step.revision_id, changed, fresh, graphic: changed.length > 0 && graphics.has(changed[0]),
    before: previous ? { revisionId: previous.revision_id, timeline: previous.timeline } : null,
    focus: frame === null ? null : frame / fps, frame, summary: step.summary, step: step.ordinal, same: step.same }
}

const DRAFTING_MS = 400
const IDLE_MS = 5000

/** The graphic the AI is writing right now, read as it writes; null when nothing is being drawn or its
 * provider only reports a design once it is complete (its steps are replayed from what they saved instead). */
export function useAiDrafting(projectId: string, runId: string, enabled: boolean): Drafting | null {
  const [drafting, setDrafting] = useState<Drafting | null>(null)
  useEffect(() => {
    setDrafting(null)
    if (!enabled) return
    let cancelled = false
    let timer = 0
    async function read() {
      let wait = DRAFTING_MS
      try {
        const value = await getDrafting(projectId, runId)
        if (cancelled) return
        setDrafting(value.source === 'live' ? value : null)
        // No AI process that shows its writing (between attempts, or a provider that cannot): look again now and then.
        if (value.source !== 'live' && value.streams === false) wait = IDLE_MS
      } catch {
        // A missed read is retried.
      }
      if (!cancelled) timer = window.setTimeout(read, wait)
    }
    void read()
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [enabled, projectId, runId])
  return enabled ? drafting : null
}
