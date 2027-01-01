import { t } from './i18n'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { getDrafting, getEditingFrame } from './api'
import type { Drafting } from './api'
import type { AiLive } from './aiLive'
import { AiDrawing } from './AiDrawing'
import { FrameWait } from './FrameWait'

type Props = { projectId: string; csrf: string; runId: string; ai: AiLive
  /** Graphics already watched being written live: their step only cuts to the result. */
  drawn: ReadonlySet<string>
  /** The step whose picture is on screen, once it is. */
  onShown?: (step: number) => void
  /** Shown until the AI saves a change of its own: what it is doing meanwhile. */
  idle?: ReactNode }
type Shown = { step: number; after: string; before: string | null; graphic: boolean }
type Replay = { step: number; drafting: Drafting }

/** Resolves once a picture can be painted, so what is on the stage stays until the next one is really there. */
async function painted(source: string | null) {
  if (!source || typeof Image === 'undefined') return
  const image = new Image()
  image.src = source
  await image.decode().catch(() => undefined)
}

/** The picture while the AI edits: the frame it just changed, from the version it just saved.
 * A graphic it designed is written out again from its saved page, a caption is drawn in over the
 * same frame without it, and a changed shot cuts in. */
export function AiStage({ projectId, csrf, runId, ai, drawn, onShown, idle }: Props) {
  const [shown, setShown] = useState<Shown | null>(null)
  const [replay, setReplay] = useState<Replay | null>(null)
  const [missed, setMissed] = useState<number | null>(null)
  const { revisionId, frame, before, graphic, step } = ai
  const element = graphic ? ai.changed[0] ?? null : null
  useEffect(() => {
    if (!revisionId || frame === null) return
    const abort = new AbortController()
    const still = (revision: string) => getEditingFrame(csrf, projectId, runId, revision, frame, abort.signal).then((value) => value.image_data_url)
    // The frame without the change only matters when something is drawn over it; a frame past the old cut's end has none.
    const without = graphic && before && frame < before.timeline.duration_frames ? still(before.revisionId).catch(() => null) : Promise.resolve(null)
    void Promise.all([still(revisionId), without])
      .then(async (pictures) => { await Promise.all(pictures.map(painted)); return pictures })
      .then(([after, earlier]) => { if (!abort.signal.aborted) setShown({ step, after, before: earlier, graphic }) })
      .catch(() => { if (!abort.signal.aborted) setMissed(step) })
    return () => abort.abort()
  }, [projectId, csrf, runId, revisionId, frame, step]) // eslint-disable-line react-hooks/exhaustive-deps

  // A designed graphic not watched live is drawn out again from the page its step saved.
  useEffect(() => {
    if (!revisionId || !element || drawn.has(element)) return
    const abort = new AbortController()
    getDrafting(projectId, runId, { revisionId, elementId: element }, abort.signal)
      .then((value) => { if (!abort.signal.aborted && value.length) setReplay({ step, drafting: value }) })
      .catch(() => undefined) // a caption, or an older built-in graphic: the picture is drawn in instead
    return () => abort.abort()
  }, [projectId, runId, revisionId, element, step]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (shown) onShown?.(shown.step) }, [shown, onShown])

  if (replay && replay.step === step && ai.timeline && revisionId && element) {
    return <AiDrawing key={step} projectId={projectId} csrf={csrf} runId={runId} timeline={ai.timeline} drafting={replay.drafting}
      saved={{ revisionId, elementId: element }} upto={replay.drafting.length ?? 0} />
  }
  // Before the AI has changed anything there is no picture to make: the stage says what it is doing instead.
  if (!shown && frame === null && idle) return idle
  // Until the first picture arrives the stage stays dark and says so, rather than standing empty.
  if (!shown) return <FrameWait failed={missed === step} />
  const at = frame === null ? '' : t(`${Math.floor(ai.focus ?? 0)} 秒的畫面`, `The picture at ${Math.floor(ai.focus ?? 0)}s`)
  // A graphic just watched being written live is already drawn: its saved picture simply replaces the drawing.
  const draw = shown.before && !(element && drawn.has(element))
  return <div className="rv-ai-stage" key={shown.step}>
    {draw && <img className="rv-ai-frame" decoding="sync" src={shown.before!} alt="" aria-hidden="true" />}
    <img decoding="sync" className={`rv-ai-frame ${draw ? 'is-drawing' : 'is-cut'}`} src={shown.after} alt={at} />
    {draw && <span className="rv-ai-pen" aria-hidden="true" />}
  </div>
}

