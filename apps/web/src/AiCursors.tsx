import { px } from './size'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { AIMark } from './AIMark'
import type { AiBeside, AiSigns, Doing } from './api'
import { quietAfter } from './doing'
import { t } from './i18n'
import { providerName } from './providerContext'

/** What a cursor points at: clips of the timeline by their ids, the first of which is there; else the beginning of a track; or a
 * place in the picture, from 0 to 1 either way. */
export type Pointed = { /** Anything else on the page, the last that fits. */ css?: string; clips?: string[]; track?: 'shot' | 'music'; picture?: { x: number; y: number } }
export type Cursor = { who: 'main' | AiBeside['who']; provider: string | undefined; does: string; state: 'working' | 'thinking' | 'quiet'; at: Pointed }

export const stateOf = (ai: AiSigns, now: number): Cursor['state'] =>
  now - Date.parse(ai.at) > quietAfter(ai) * 1000 ? 'quiet' : ai.doing === 'thinking' || ai.doing === 'asking' || ai.doing === 'retrying' ? 'thinking' : 'working'

type Box = { left: number; top: number; right: number; bottom: number }
type Placed = { x: number; y: number; tag: { x: number; y: number }; small: boolean; edge?: 'left' | 'right' | 'up' | 'down' }
const POINTER = 18, TAG_HIGH = 24, SMALL = 24  // at the page's plain size
const shared = (a: Box, b: Box) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top))
const box = (x: number, y: number, w: number, h: number): Box => ({ left: x, top: y, right: x + w, bottom: y + h })

/** Where the tip and the name go so that they stand on as few words as can be, inside the page: the name shrinks to the AI's own
 * mark where there is no room for it. tips: the places on the thing that may be pointed at, the best first. */
export function place(tips: { x: number; y: number }[], wide: number, words: readonly Box[], page: Box): Omit<Placed, 'edge'> {
  let best: (Omit<Placed, 'edge'> & { cost: number }) | null = null
  for (const [w, h, small] of [[wide, px(TAG_HIGH), false], [px(SMALL), px(SMALL), true]] as const) {
    tips.forEach((tip, order) => {
      const own = words.reduce((sum, one) => sum + shared(one, box(tip.x, tip.y, px(POINTER), px(POINTER))), 0)
      for (const [n, tag] of [[px(POINTER) - 3, px(POINTER) - 5], [px(POINTER) - 3, -h - 1], [-w - 4, px(POINTER) - 5], [-w - 4, -h - 1], [px(POINTER) + 2, -2], [-w - 4, -2]].entries()) {
        const at = box(tip.x + tag[0], tip.y + tag[1], w, h)
        const outside = w * h - shared(at, page)
        const cost = own + words.reduce((sum, one) => sum + shared(one, at), 0) + outside * 20 + order * 3 + n + (small ? 40 : 0)
        if (!best || cost < best.cost) best = { x: tip.x, y: tip.y, tag: { x: tag[0], y: tag[1] }, small, cost }
      }
    })
  }
  const { cost: _, ...found } = best!
  return found
}

const TRACKS = { shot: '.nle-track.is-shot', music: '.nle-track.is-music' }
const WORDS = '.ai-done-row b, .ai-done-row i, .nle-clip > span, .nle-clip-name, .nle-head-btn, .nle-language, .nle-tick, .nle-clock, .nle-toolbar button, .rv-at-say'

/** Whether it still works at the film: one that handed over is done, though its program waits until Clipen has made the last of it. */
export const atWork = (ai: AiSigns) => ai.doing !== 'over' && !(ai.doing === 'tool' && ai.tool === 'hand_over')

/** One cursor for every AI that is really at work: it stands where that AI last was, and nowhere else. The page's own pointer goes
 * through it. */
export function AiCursors({ studio, cursors }: { studio: RefObject<HTMLElement | null>; cursors: Cursor[] }) {
  const layer = useRef<HTMLDivElement>(null)
  const [placed, setPlaced] = useState<Record<string, Placed>>({})
  const [carried, setCarried] = useState(false)
  const latest = useRef(cursors)
  latest.current = cursors
  const find = useRef(() => {})
  find.current = () => {
    const root = studio.current, page = root?.getBoundingClientRect()
    if (!root || !page || !page.width) return
    const lanes = root.querySelector('.nle-scroll')?.getBoundingClientRect(), head = root.querySelector('.nle-corner')?.getBoundingClientRect().width ?? 0
    const within: Box = { left: Math.max(page.left, 4), top: Math.max(page.top, 4), right: Math.min(page.right, innerWidth - 4), bottom: Math.min(page.bottom, innerHeight - 4) }
    const seen: Box | null = lanes ? { left: lanes.left + head, top: lanes.top, right: Math.min(lanes.right, within.right), bottom: Math.min(lanes.bottom, within.bottom) } : null
    const words: Box[] = [...root.querySelectorAll(WORDS)].map((one) => one.getBoundingClientRect()).filter((one) => one.width > 0 && one.bottom > within.top && one.top < within.bottom)
    const next: Record<string, Placed> = {}
    for (const cursor of latest.current) {
      const wide = (layer.current?.querySelector<HTMLElement>(`[data-who="${cursor.who}"] .ai-cursor-name b`)?.offsetWidth ?? px(80)) + px(34)
      const thing = target(root, cursor.at)
      if (!thing) continue
      let tips: { x: number; y: number }[], edge: Placed['edge']
      if (thing.in === 'picture') tips = [{ x: thing.box.left, y: thing.box.top }]
      else {
        const one = thing.box
        if (!seen) continue
        const x0 = Math.max(one.left, seen.left), x1 = Math.min(one.right, seen.right), y0 = Math.max(one.top, seen.top), y1 = Math.min(one.bottom, seen.bottom)
        if (x1 - x0 < 3 || y1 - y0 < 3) {
          // Scrolled away: the edge says which way it is, and the timeline stays where the person has it.
          edge = one.right <= seen.left + 3 ? 'left' : one.left >= seen.right - 3 ? 'right' : one.bottom <= seen.top + 3 ? 'up' : 'down'
          const y = Math.min(seen.bottom - px(30), Math.max(seen.top + 4, (one.top + one.bottom) / 2 - 8)), x = Math.min(seen.right - px(24), Math.max(seen.left + 4, (one.left + one.right) / 2))
          tips = [edge === 'left' ? { x: seen.left + 2, y } : edge === 'right' ? { x: seen.right - px(20), y } : { x, y: edge === 'up' ? seen.top + 2 : seen.bottom - px(26) }]
        } else {
          const w = x1 - x0, h = y1 - y0
          tips = thing.start ? [{ x: x0 + 6, y: y0 + 5 }] : [{ x: x0 + w * .55, y: y0 + Math.min(8, h * .3) }, { x: x1 - Math.min(9, w / 2), y: y1 - Math.min(9, h / 2) }, { x: x1 - Math.min(9, w / 2), y: y0 + Math.min(8, h * .3) }, { x: x0 + w / 2, y: y1 - 5 }]
        }
      }
      const spot = place(tips, wide, words, within)
      next[cursor.who] = { ...spot, x: spot.x - page.left, y: spot.y - page.top, edge }
      // The next one keeps off this one.
      words.push(box(spot.x, spot.y, px(POINTER), px(POINTER)), box(spot.x + spot.tag.x, spot.y + spot.tag.y, spot.small ? px(SMALL) : wide, px(TAG_HIGH)))
    }
    setPlaced((before) => JSON.stringify(before) === JSON.stringify(next) ? before : next)
  }
  const key = JSON.stringify(cursors.map((one) => [one.who, one.at, one.does]))
  useLayoutEffect(() => { setCarried(false); find.current() }, [key])
  useEffect(() => {
    const root = studio.current
    if (!root) return
    // The timeline is scrolled, zoomed or played past: the cursor stays on its clip at once and does not swim after it.
    const carry = () => { setCarried(true); find.current() }
    const sized = new ResizeObserver(carry)
    sized.observe(root)
    const canvas = root.querySelector('.nle-canvas')
    if (canvas) sized.observe(canvas)
    root.addEventListener('scroll', carry, true)
    window.addEventListener('scroll', carry, true)
    const now = window.setInterval(() => find.current(), 600)
    return () => { sized.disconnect(); root.removeEventListener('scroll', carry, true); window.removeEventListener('scroll', carry, true); window.clearInterval(now) }
  }, [studio])
  return <div className="ai-cursors" ref={layer} aria-hidden="true">
    {cursors.map((cursor) => {
      const at = placed[cursor.who]
      return <div key={cursor.who} data-who={cursor.who} data-state={cursor.state} data-edge={at?.edge} className={`ai-cursor${carried ? ' is-carried' : ''}${at?.small ? ' is-small' : ''}${at ? '' : ' is-nowhere'}`} style={at && { transform: `translate(${at.x}px, ${at.y}px)` }}>
        <svg viewBox="0 0 18 18" width={`${POINTER / 16}rem`} height={`${POINTER / 16}rem`}>{at?.edge ? <path d="M3 9l11-6v12z" /> : <path d="M1 1l6 15.5 2.6-6.4L16.5 7z" />}</svg>
        <span className="ai-cursor-name" style={at && { left: at.tag.x, top: at.tag.y }}><AIMark id={cursor.provider} /><b>{providerName(cursor.provider)} {cursor.does}</b></span>
      </div>
    })}
  </div>
}

function target(root: HTMLElement, at: Pointed): { in: 'picture' | 'timeline'; box: Box; start?: boolean } | null {
  if (at.css) {
    const one = [...root.querySelectorAll(at.css)].at(-1)?.getBoundingClientRect()
    if (!one) return null
    const x = one.right - Math.min(12, one.width / 2), y = one.bottom - Math.min(9, one.height / 2)
    return { in: 'picture', box: { left: x, top: y, right: x, bottom: y } }
  }
  if (at.picture) {
    const film = root.querySelector('.rv-stage > .ai-glow')?.getBoundingClientRect()
    if (film) { const x = film.left + film.width * at.picture.x, y = film.top + film.height * at.picture.y; return { in: 'picture', box: { left: x, top: y, right: x, bottom: y } } }
  }
  for (const id of at.clips ?? []) {
    const clip = root.querySelector(`.nle-clip[data-id="${CSS.escape(id)}"]`)
    if (clip) return { in: 'timeline', box: clip.getBoundingClientRect() }
  }
  const lane = root.querySelector(`${TRACKS[at.track ?? 'shot']} .nle-lane`)
  // No song yet: what it looks for has no place on the timeline, so it stands beside it.
  const corner = lane ? null : root.querySelector('.nle-corner')?.getBoundingClientRect()
  if (corner) return { in: 'picture', box: { left: corner.left + 8, top: corner.top + 1, right: corner.left + 8, bottom: corner.top + 1 } }
  return lane && { in: 'timeline', box: lane.getBoundingClientRect(), start: true }
}

/** What each AI beside the one that cuts is there for. */
export const besideDoes = (who: AiBeside['who']) => who === 'second' ? t('看粗剪', 'on the rough cut') : t('找配樂', 'on the music')

/** The AIs while there is no film yet: each at the row of what it is doing (WaitingFootage.tsx, WorkDone). The blocks of a row grow with
 * the time, so it is the row's name that is pointed at. */
export function WaitingCursors({ studio, doing, provider }: { studio: RefObject<HTMLElement | null>; doing: Doing | null; provider: string | undefined }) {
  if (!doing) return null
  const now = Date.now(), row = (n: string) => `.ai-done-row:first-child > b, .ai-done-row:${n}:has(i.is-now) > b`
  return <AiCursors studio={studio} cursors={[
    ...(doing.ai && atWork(doing.ai) ? [{ who: 'main' as const, provider, does: t('剪片', 'on the cut'), state: stateOf(doing.ai, now), at: { css: row('not(:nth-child(2))') } }] : []),
    ...(doing.beside ?? []).filter(atWork).map((one): Cursor => ({ who: one.who, provider, does: besideDoes(one.who), state: stateOf(one, now), at: { css: one.who === 'songs' ? '.ai-done-row:nth-child(2) > b' : row('not(:nth-child(2))') } }))]} />
}
