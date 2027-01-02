import { useEffect, useRef, useState } from 'react'
import { getDoing } from './api'
import type { AiCall, AiSigns, Doing, FilmEdit, FilmElement } from './api'
import { editPlace, editText } from './filmFacts'

type Say = (zh: string, en: string) => string
const POLL_MS = 800

/** Follows what the AI is at while it works: read from what its program and its tools tell anyway, so it is asked nothing.
 * null until the first answer, and once it is over. */
export function useDoing(projectId: string, runId: string | undefined, enabled: boolean): Doing | null {
  const [doing, setDoing] = useState<Doing | null>(null)
  useEffect(() => {
    setDoing(null)
    if (!enabled || !runId) return
    let over = false, timer = 0, last = 0, calls: AiCall[] = []
    const read = async () => {
      // Nobody sees it on a page that is put away.
      if (!document.hidden) {
        try {
          const next = await getDoing(projectId, runId, last)
          if (over) return
          if (next.calls.length) calls = [...calls, ...next.calls].slice(-240)
          last = next.last
          setDoing({ ...next, calls })
        } catch { /* The next reading tells it. */ }
      }
      if (!over) timer = window.setTimeout(() => void read(), POLL_MS)
    }
    void read()
    return () => { over = true; window.clearTimeout(timer) }
  }, [projectId, runId, enabled])
  return doing
}

/** Where on the timeline the AI is: what it last looked at, and everything it made different in this change, by the timeline's
 * own ids. ready: the shots whose new picture is there, with their file. */
export type Spots = { looking: string[]; changed: string[]; gone: string[]; ready: Record<string, AiCall & { is: 'made' }> }

/** shots: the ids of the film's shots on the timeline, in order; elements: what is in its picture. */
export function spotsOf(calls: readonly AiCall[], shots: readonly string[], elements: readonly FilmElement[]): Spots {
  const changed = new Set<string>(), gone = new Set<string>(), looking = new Set<string>(), ready: Spots['ready'] = {}
  const at = (here: number | null | undefined) => here ? shots[here - 1] : undefined
  for (const call of calls) {
    if (call.is === 'made') { const id = at(call.here); if (id) ready[id] = call; continue }
    if (call.looks) { looking.clear(); for (const look of call.looks) for (const n of look.here) { const id = at(n); if (id) looking.add(id) } }
    for (const edit of call.edits ?? []) {
      looking.clear()
      const id = at(edit.here)
      if (id) { changed.add(id); delete ready[id]; if (edit.gone) gone.add(id); else gone.delete(id) }
      for (const change of edit.changes) {
        const its = elements.filter((one) => (one.shot ?? null) === edit.shot)
        const touched = change.what === 'layer' ? its.filter((one) => one.name === change.name && one.kind !== 'shot' && one.kind !== 'join')
          : change.what === 'join' ? its.filter((one) => one.kind === 'join')
            : change.what === 'music' ? elements.filter((one) => one.kind === 'music')
              : change.what === 'captions' ? elements.filter((one) => one.kind === 'caption')
                : ['shot', 'footage', 'seconds', 'sound', 'style', 'film_look', 'order'].includes(change.what) ? [] : its.filter((one) => one.kind === 'shot')
        for (const one of touched) {
          changed.add(one.id)
          if ((change.what === 'layer' && change.is === 'gone') || ('now' in change && !change.now)) gone.add(one.id); else gone.delete(one.id)
        }
      }
    }
  }
  return { looking: [...looking], changed: [...changed], gone: [...gone], ready }
}

/** One place of a call to go to and what to say there. here: the shot's number in the film on the page; null: over the whole film. */
export type Stop = { key: string; here: number | null; kind: 'look' | 'edit' | 'made'; text: string
  /** It is of a shot that the film on the page does not have yet. */ away?: boolean }
/** Where an edit is, by the film on the page: a shot that was put in or taken out has given the others another number in the AI's own. */
function placeHere(edit: FilmEdit & { here: number | null }, t: Say): string {
  return edit.here || edit.shot === null ? editPlace({ shot: edit.shot, n: edit.here, changes: [] }, t) : t('新加的鏡頭', 'A new shot')
}
const isNew = (edit: FilmEdit & { here: number | null }) => edit.here === null && edit.changes[0]?.what === 'shot' && edit.changes[0].is === 'new'
/** The places of one call in the order of the film: a call can change many shots at once, and then says so. */
export function stopsOf(call: AiCall, t: Say): Stop[] {
  if (call.is === 'made') return call.here ? [{ key: `${call.id}`, here: call.here, kind: 'made', text: t(`第 ${call.here} 顆換上新的了`, `Shot ${call.here}: the new one is here`) }] : []
  if (call.looks) {
    const here = [...new Set(call.looks.flatMap((look) => look.here))].sort((a, b) => a - b)
    const spare = call.looks.some((look) => !look.here.length)
    const stops = here.map((n): Stop => ({ key: `${call.id}-${n}`, here: n, kind: 'look', text: t(`看第 ${n} 顆的毛片`, `Looking at the footage of shot ${n}`) }))
    return stops.length || !spare ? stops : [{ key: `${call.id}`, here: null, kind: 'look', text: t('在找別段毛片', 'Looking at other footage') }]
  }
  // The first writing of a film is the film the page shows from then on: its numbers are the page's.
  const whole = call.tool === 'write_film' && Boolean(call.edits?.every(isNew))
  return (call.edits ?? []).map((edit, n): Stop => {
    const [first, ...more] = edit.changes, place = placeHere(whole ? { ...edit, here: edit.n } : edit, t)
    const away = edit.shot !== null && edit.here === null
    // That it is new is all there is to say of a new one.
    const said = !first || (isNew(edit) && !whole) ? place : t(`${place}：${editText(first, t)}`, `${place}: ${editText(first, t)}`)
    return { key: `${call.id}-${n}`, here: edit.here, kind: 'edit', ...(away ? { away } : {}), text: t(`${said}${more.length ? `，還有 ${more.length} 處` : ''}`, `${said}${more.length ? ` and ${more.length} more` : ''}`) }
  }).sort((a, b) => (a.here ?? 0) - (b.here ?? 0))
}

/** A program that tells of its thinking as it goes is quiet for no longer than this; one that does not may be, and be well. */
export const quietAfter = (ai: Pick<AiSigns, 'speaks'>) => ai.speaks ? 3 * 60 : 8 * 60

const long = (seconds: number, t: Say) => seconds < 60 ? t(`${seconds} 秒`, `${seconds}s`) : t(`${Math.floor(seconds / 60)} 分 ${String(seconds % 60).padStart(2, '0')} 秒`, `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, '0')}s`)

/** What Clipen does for the AI meanwhile: the AI waits for it. */
function toolText(tool: string | undefined, t: Say): string {
  if (tool === 'look_closer' || tool === 'see_footage') return t('正在切毛片', 'Cutting stills of the footage')
  if (tool === 'listen') return t('正在聽毛片', 'Listening to the footage')
  if (tool === 'change_film' || tool === 'write_film') return t('正在套用', 'Putting the changes in')
  if (tool === 'hand_over') return t('正在收尾', 'Finishing up')
  return t('正在做', 'Working')
}

/** What the AI's program does, as it says itself, and since when; never a guess at what it thinks. */
export function signText(ai: AiSigns, now: number, t: Say): { tone: 'working' | 'held' | 'quiet'; text: string } | null {
  if (ai.doing === 'over') return null
  const since = Math.max(0, Math.floor((now - Date.parse(ai.since)) / 1000)), silent = Math.max(0, Math.floor((now - Date.parse(ai.at)) / 1000))
  if (ai.doing === 'retrying') {
    const left = ai.retry?.again_at ? Math.max(0, Math.ceil((Date.parse(ai.retry.again_at) - now) / 1000)) : null
    const when = left ? t(`，${left} 秒後自己再試`, `; trying again in ${left}s`) : t('，正在再試', '; trying again')
    const tries = ai.retry?.attempt ? t(`（第 ${ai.retry.attempt} 次）`, ` (try ${ai.retry.attempt})`) : ''
    return { tone: 'held', text: (ai.retry?.why === 'limit' ? t(`AI 那邊限制了用量${when}`, `The AI’s service is limiting use${when}`) : ai.retry?.why === 'busy' ? t(`AI 那邊太忙${when}`, `The AI’s service is busy${when}`) : t(`連不上 AI${when}`, `Cannot reach the AI${when}`)) + tries }
  }
  if (silent >= quietAfter(ai) && ai.doing !== 'tool') return { tone: 'quiet', text: t(`AI 已經 ${Math.floor(silent / 60)} 分鐘沒有任何回應`, `No sign from the AI for ${Math.floor(silent / 60)} min`) }
  if (ai.doing === 'tool') return { tone: 'working', text: `${toolText(ai.tool, t)} ${long(since, t)}` }
  if (ai.doing === 'writing') return { tone: 'working', text: t(`AI 正在寫 ${long(since, t)}`, `The AI is writing, ${long(since, t)}`) }
  if (ai.doing === 'asking') return { tone: 'working', text: t(`等 AI 回應 ${long(since, t)}`, `Waiting for the AI, ${long(since, t)}`) }
  return { tone: 'working', text: t(`AI 正在想 ${long(since, t)}`, `The AI is thinking, ${long(since, t)}`) }
}

const WALK_MS = 750
// However many one call changed, they are gone through in this long.
const SWEEP_MS = 4200
type Step = { stop: Stop; /** How many places its call has. */ of: number; /** How long it is shown before the next. */ ms: number; last: boolean }
/** Goes through the places of each new call in the order of the film, one by one, and stays at the last. A call makes all its changes
 * at once, so many of them go by quickly. */
export function useWalk(calls: readonly AiCall[] | undefined, t: Say): Step | null {
  const [queue, setQueue] = useState<Step[]>([])
  const [shown, setShown] = useState<Step | null>(null)
  const seen = useRef<number | null>(null)
  const last = calls?.at(-1)?.id ?? 0
  useEffect(() => {
    if (!calls) { seen.current = null; setQueue([]); setShown(null); return }
    // What was done before the page was opened is not gone through again: only where it was last is said.
    const fresh = seen.current === null ? calls.slice(-1) : calls.filter((call) => call.id > seen.current!)
    const opened = seen.current === null
    seen.current = last
    const next = fresh.flatMap((call): Step[] => {
      const stops = stopsOf(call, t), ms = Math.max(110, Math.min(WALK_MS, SWEEP_MS / Math.max(1, stops.length)))
      const steps = stops.map((stop, n) => ({ stop, of: stops.length, ms, last: n === stops.length - 1 }))
      return opened ? steps.slice(-1) : steps
    })
    if (next.length) setQueue((before) => [...before, ...next].slice(-120))
  }, [last, Boolean(calls)]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!queue.length) return
    const timer = window.setTimeout(() => { setShown(queue[0]); setQueue((rest) => rest.slice(1)) }, shown?.ms ?? 0)
    return () => window.clearTimeout(timer)
  }, [queue, shown])
  return shown
}
