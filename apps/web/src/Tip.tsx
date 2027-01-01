import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { layerOf, lifted } from './HelpPopover'
import { StudioIcon } from './StudioIcon'
import type { StudioIconName } from './StudioIcon'

/** Attributes that give an icon-only control its tooltip and its accessible name. */
function tipProps(text: string): { 'data-tip': string; 'aria-label': string } {
  return { 'data-tip': text, 'aria-label': text }
}

type IconButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'children'> & {
  label: string
  icon?: StudioIconName
  glyph?: ReactNode
  badge?: ReactNode
  tone?: 'ghost' | 'secondary' | 'primary'
}

/** A button drawn as an icon; the text it replaces is its tooltip and its accessible name. */
export function IconButton({ label, icon, glyph, badge, tone = 'secondary', className = '', type = 'button', ...rest }: IconButtonProps) {
  return <button type={type} className={`button ${tone} icon-btn ${className}`.trim()} {...tipProps(label)} {...rest}>
    {icon ? <StudioIcon name={icon} size={16} /> : <span className="icon-btn-glyph" aria-hidden="true">{glyph}</span>}
    {badge !== undefined && badge !== null && badge !== false && <span className="icon-btn-badge" aria-hidden="true">{badge}</span>}
  </button>
}

type Place = 'below' | 'above' | 'right' | 'left'
type Shown = { text: string; left: number; top: number; place: Place; /** Where its little point stands along the side that faces the thing. */ point: number }
type Box = { left: number; top: number; right: number; bottom: number }

const GAP = 6
// The next row begins close under a bar.
const BAR_GAP = 3
const EDGE = 8
// What a tip never lies on while there is another side for it: what is pressed or written into, and the bars.
const KEEP_OFF = 'button, a[href], input, textarea, select, [role=tab], .topbar, .workspace-bar'
const shared = (a: Box, b: Box) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top))

/** Where a tip of this size stands: off the bar its thing is in (the page's or the player's) and not only off the thing, inside the window, and on the side
 * where it covers the least of what is used. */
export function tipPlace(anchor: Box, bar: Box | null, size: { width: number; height: number }, others: readonly Box[], view: { width: number; height: number }): Omit<Shown, 'text'> {
  const from = { ...anchor, top: Math.min(anchor.top, bar?.top ?? anchor.top), bottom: Math.max(anchor.bottom, bar?.bottom ?? anchor.bottom) }
  const x = (anchor.left + anchor.right) / 2, y = (anchor.top + anchor.bottom) / 2
  const inX = (left: number) => Math.min(Math.max(left, EDGE), Math.max(EDGE, view.width - size.width - EDGE)), inY = (top: number) => Math.min(Math.max(top, EDGE), Math.max(EDGE, view.height - size.height - EDGE))
  const gap = bar ? BAR_GAP : GAP
  const sides: [Place, number, number][] = [['below', inX(x - size.width / 2), from.bottom + gap], ['above', inX(x - size.width / 2), from.top - gap - size.height],
    ...(bar ? [] : [['right', anchor.right + GAP, inY(y - size.height / 2)], ['left', anchor.left - GAP - size.width, inY(y - size.height / 2)]] as [Place, number, number][])]
  let best = { place: sides[0][0], left: sides[0][1], top: sides[0][2] }, least = Infinity
  sides.forEach(([place, left, top], order) => {
    const at = { left, top, right: left + size.width, bottom: top + size.height }
    const outside = size.width * size.height - shared(at, { left: EDGE, top: EDGE, right: view.width - EDGE, bottom: view.height - EDGE })
    const cost = outside * 100 + others.reduce((sum, one) => sum + shared(one, at), 0) + order
    if (cost < least) { least = cost; best = { place, left, top } }
  })
  const along = best.place === 'below' || best.place === 'above' ? x - best.left : y - best.top, length = best.place === 'below' || best.place === 'above' ? size.width : size.height
  return { ...best, point: Math.min(Math.max(along, 10), length - 10) }
}

/** One tooltip for the whole page: reads data-tip, so it is never clipped by a panel and never sits off-screen. */
export function TipLayer() {
  const [target, setTarget] = useState<HTMLElement | null>(null)
  const [shown, setShown] = useState<Shown | null>(null)
  const bubble = useRef<HTMLDivElement>(null)
  const timer = useRef<number | undefined>(undefined)

  useEffect(() => {
    const find = (node: EventTarget | null) => (node instanceof Element ? node.closest<HTMLElement>('[data-tip]') : null)
    const hide = () => { window.clearTimeout(timer.current); setTarget(null) }
    // Once something is pressed its tip has said what it had to: it comes back only after the pointer has been elsewhere, also when
    // the page changes under a pointer that stays where it is.
    let done: DOMRect | null = null
    const press = (event: PointerEvent) => { done = find(event.target)?.getBoundingClientRect() ?? null; hide() }
    const move = (event: PointerEvent) => { if (done && (event.clientX < done.left || event.clientX > done.right || event.clientY < done.top || event.clientY > done.bottom)) done = null }
    const over = (event: PointerEvent) => {
      if (event.pointerType === 'touch') return
      move(event)
      if (done) return
      const next = find(event.target)
      if (!next) return
      window.clearTimeout(timer.current)
      timer.current = window.setTimeout(() => setTarget(next), 280)
    }
    const out = (event: PointerEvent) => {
      const from = find(event.target)
      if (from && from !== find(event.relatedTarget)) hide()
    }
    const focus = (event: FocusEvent) => {
      const next = find(event.target)
      if (next && (event.target as HTMLElement).matches(':focus-visible')) { window.clearTimeout(timer.current); setTarget(next) }
    }
    const key = (event: KeyboardEvent) => { if (event.key === 'Escape') hide() }
    document.addEventListener('pointerover', over)
    document.addEventListener('pointerout', out)
    document.addEventListener('focusin', focus)
    document.addEventListener('focusout', hide)
    document.addEventListener('pointerdown', press)
    document.addEventListener('pointermove', move)
    document.addEventListener('keydown', key)
    window.addEventListener('scroll', hide, true)
    window.addEventListener('resize', hide)
    return () => {
      window.clearTimeout(timer.current)
      document.removeEventListener('pointerover', over)
      document.removeEventListener('pointerout', out)
      document.removeEventListener('focusin', focus)
      document.removeEventListener('focusout', hide)
      document.removeEventListener('pointerdown', press)
      document.removeEventListener('pointermove', move)
      document.removeEventListener('keydown', key)
      window.removeEventListener('scroll', hide, true)
      window.removeEventListener('resize', hide)
    }
  }, [])

  // What is taken off the page tells nobody that the pointer left it: its tip goes with it.
  useEffect(() => {
    if (!target) return
    const watch = window.setInterval(() => { if (!target.isConnected || !target.getClientRects().length) setTarget(null) }, 200)
    return () => window.clearInterval(watch)
  }, [target])

  const said = target?.getAttribute('data-tip') ?? ''
  // What can be read in full on the page already is not said a second time.
  const text = target && target.textContent?.trim() === said && target.scrollWidth <= target.clientWidth + 1 ? '' : said
  useLayoutEffect(() => {
    if (!target || !text || !target.isConnected) { setShown(null); return }
    lifted(bubble.current)
    const box = bubble.current
    if (!box) return
    const bar = target.closest('.topbar, .workspace-bar, .rv-player')?.getBoundingClientRect() ?? null
    const others = [...document.querySelectorAll<HTMLElement>(KEEP_OFF)].filter((one) => one !== target && !one.contains(target) && !target.contains(one) && one.checkVisibility()).map((one) => one.getBoundingClientRect())
    setShown({ text, ...tipPlace(target.getBoundingClientRect(), bar, { width: box.offsetWidth, height: box.offsetHeight }, others, { width: window.innerWidth, height: window.innerHeight }) })
  }, [target, text])

  if (!target || !text) return null
  return createPortal(
    <div ref={bubble} popover="manual" className={`tip-bubble${shown ? ` is-${shown.place}` : ''}`} role="tooltip"
      style={{ left: shown?.left ?? 0, top: shown?.top ?? 0, visibility: shown ? 'visible' : 'hidden', ['--point' as string]: `${shown?.point ?? 0}px` }}>{text}</div>,
    layerOf(target))
}
