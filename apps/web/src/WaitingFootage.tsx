import { t } from './i18n'
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { AiFloat } from './AiFloat'
import { footageMoments, lastSign, momentSeconds, tempoAt, workBlocks } from './aiMotion'
import type { Moment } from './aiMotion'
import { getInventory, getInventoryItems } from './api'
import type { InventoryItem } from './api'
import type { ProductionProgress } from './productionStages'

// How far each run has got through its footage, so coming back to the page goes on from there and shows nothing again.
const places = new Map<string, number>()
const MOST_PAGES = 3

async function footage(projectId: string): Promise<InventoryItem[]> {
  const run = (await getInventory(projectId)).current
  const found: InventoryItem[] = []
  for (let page = 0, offset: number | null = 0; run && offset !== null && page < MOST_PAGES; page += 1) {
    const value = await getInventoryItems(projectId, run.run_id, offset)
    found.push(...value.items)
    offset = value.next_offset
  }
  return found
}

/** Before the first cut: the person's own footage, one picture after another, each shown once. It moves on when the AI
 * has done something since the last one, so a still page means a still AI, and the end of the footage is where it stops. */
export function WaitingFootage({ projectId, runId, progress, fallback }: { projectId: string; runId: string; progress: ProductionProgress | null | undefined; fallback: ReactNode }) {
  const [found, setFound] = useState<{ clips: number; moments: Moment[] } | null>(null)
  const [at, setAt] = useState(() => places.get(runId) ?? 0)
  useEffect(() => {
    let disposed = false
    void footage(projectId).then((items) => { if (!disposed) setFound(footageMoments(projectId, items)) }).catch(() => undefined) // the words below stand instead
    return () => { disposed = true }
  }, [projectId])
  const moments = found?.moments ?? []
  const count = moments.length
  const last = lastSign(progress), signal = `${last}:${progress?.activity.at(-1)?.sequence ?? ''}`
  const read = useRef({ signal, last }), moved = useRef({ signal: '', when: 0 })
  useEffect(() => { read.current = { signal, last } }, [signal, last])
  useEffect(() => {
    if (!count) return
    moved.current = { signal: read.current.signal, when: Date.now() }
    const timer = window.setInterval(() => {
      const now = Date.now()
      if (document.hidden || read.current.signal === moved.current.signal || now - moved.current.when < momentSeconds(count) * 1000 || tempoAt(read.current.last, now) === 'quiet') return
      moved.current = { signal: read.current.signal, when: now }
      setAt((value) => Math.min(count - 1, value + 1))
    }, 500)
    return () => window.clearInterval(timer)
  }, [count])
  useEffect(() => { places.set(runId, at) }, [runId, at])
  if (!found || !count) return <>{fallback}</>
  const here = Math.min(at, count - 1)
  return <div className="ai-footage">
    <div className="ai-footage-strip" aria-hidden="true">
      {moments.slice(Math.max(0, here - 2), here + 3).map((moment, index) => {
        const place = Math.max(0, here - 2) + index - here
        const picture = <img src={moment.src} alt="" onError={() => setFound((value) => value && { ...value, moments: value.moments.filter((entry) => entry.key !== moment.key) })} />
        return <figure key={moment.key} className={place === 0 ? 'is-now' : undefined} style={{ ['--place' as string]: place }}>
          <AiFloat beat={place}>{picture}</AiFloat>
        </figure>
      })}
    </div>
    <p className="ai-footage-name" aria-hidden="true"><strong key={here}>{moments[here].name}</strong><span>{t(`你的 ${found.clips.toLocaleString()} 段素材`, `Your ${found.clips.toLocaleString()} clips`)}</span></p>
  </div>
}

const ROWS = () => [t('看素材', 'Footage'), t('配樂', 'Music'), t('剪輯', 'Cut'), t('檢查', 'Checks')]

/** Where the timeline will be: what the AI has done so far, each move as long as it took. */
export function WorkDone({ progress }: { progress: ProductionProgress | null | undefined }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  const blocks = workBlocks(progress, now)
  return <div className="ai-done" aria-hidden="true">
    {ROWS().map((name, row) => <div className="ai-done-row" key={name}><b>{name}</b>
      <div>{blocks.filter((block) => block.row === row).map((block) => <i key={block.key} className={block.open ? 'is-now' : undefined}
        style={{ left: `${block.from * 100}%`, width: `calc(${(block.to - block.from) * 100}% - 2px)` }}>{block.label}</i>)}</div>
    </div>)}
  </div>
}
