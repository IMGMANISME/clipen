import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { createPortal } from 'react-dom'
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
  /** A short visible word beside the icon; it hides on narrow windows, where the tooltip carries it. */
  text?: string
}

/** A button drawn as an icon; the text it replaces is its tooltip and its accessible name. */
export function IconButton({ label, icon, glyph, badge, tone = 'secondary', className = '', type = 'button', text, ...rest }: IconButtonProps) {
  return <button type={type} className={`button ${tone} icon-btn${text ? ' has-text' : ''} ${className}`.trim()} {...tipProps(label)} {...rest}>
    {icon ? <StudioIcon name={icon} size={16} /> : <span className="icon-btn-glyph" aria-hidden="true">{glyph}</span>}
    {text && <span className="icon-btn-text" aria-hidden="true">{text}</span>}
    {badge !== undefined && badge !== null && badge !== false && <span className="icon-btn-badge" aria-hidden="true">{badge}</span>}
  </button>
}

type Shown = { text: string; left: number; top: number; place: 'below' | 'above' }

const GAP = 8
const EDGE = 8

/** One tooltip for the whole page: reads data-tip, so it is never clipped by a panel and never sits off-screen. */
export function TipLayer() {
  const [target, setTarget] = useState<HTMLElement | null>(null)
  const [shown, setShown] = useState<Shown | null>(null)
  const bubble = useRef<HTMLDivElement>(null)
  const timer = useRef<number | undefined>(undefined)

  useEffect(() => {
    const find = (node: EventTarget | null) => (node instanceof Element ? node.closest<HTMLElement>('[data-tip]') : null)
    const hide = () => { window.clearTimeout(timer.current); setTarget(null) }
    const over = (event: PointerEvent) => {
      if (event.pointerType === 'touch') return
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
    document.addEventListener('pointerdown', hide)
    document.addEventListener('keydown', key)
    window.addEventListener('scroll', hide, true)
    window.addEventListener('resize', hide)
    return () => {
      window.clearTimeout(timer.current)
      document.removeEventListener('pointerover', over)
      document.removeEventListener('pointerout', out)
      document.removeEventListener('focusin', focus)
      document.removeEventListener('focusout', hide)
      document.removeEventListener('pointerdown', hide)
      document.removeEventListener('keydown', key)
      window.removeEventListener('scroll', hide, true)
      window.removeEventListener('resize', hide)
    }
  }, [])

  const text = target?.getAttribute('data-tip') ?? ''
  useLayoutEffect(() => {
    if (!target || !text || !target.isConnected) { setShown(null); return }
    const anchor = target.getBoundingClientRect()
    const width = bubble.current?.offsetWidth ?? 0
    const height = bubble.current?.offsetHeight ?? 0
    const below = anchor.bottom + GAP + height <= window.innerHeight - EDGE
    const left = Math.min(Math.max(anchor.left + anchor.width / 2 - width / 2, EDGE), Math.max(EDGE, window.innerWidth - width - EDGE))
    setShown({ text, left, top: below ? anchor.bottom + GAP : anchor.top - GAP - height, place: below ? 'below' : 'above' })
  }, [target, text])

  if (!target || !text) return null
  return createPortal(
    <div ref={bubble} className={`tip-bubble${shown ? ` is-${shown.place}` : ''}`} role="tooltip"
      style={{ left: shown?.left ?? 0, top: shown?.top ?? 0, visibility: shown ? 'visible' : 'hidden' }}>{text}</div>,
    document.body)
}
