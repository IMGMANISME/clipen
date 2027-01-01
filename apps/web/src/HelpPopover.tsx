import { px } from './size'
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { StudioIcon } from './StudioIcon'
import type { StudioIconName } from './StudioIcon'

type Place = { left: number; top?: number; bottom?: number; maxHeight: number; width: number }

const WIDTH = 320
const EDGE = 16

/** Where a note over `node` belongs: in the open window it stands in, which covers the page and all that hangs on it. */
export const layerOf = (node: Element | null | undefined) => node?.closest('dialog[open]') ?? document.body
/** Lifts it over everything, so that the window it belongs to neither cuts it off nor moves it. */
export const lifted = (node: HTMLElement | null) => { if (node && typeof node.showPopover === 'function' && !node.matches(':popover-open')) node.showPopover() }

/**
 * The one place explanations live: a small "?" that opens a darkroom note.
 * Closes on Escape (focus goes back to the "?") and on a click anywhere outside.
 */
export function HelpPopover({ label, icon = 'help', children, className = '' }: { label: string; icon?: StudioIconName; children: ReactNode; className?: string }) {
  const [open, setOpen] = useState(false)
  const [place, setPlace] = useState<Place | null>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const id = useId()

  const measure = useCallback(() => {
    const anchor = trigger.current?.getBoundingClientRect()
    if (!anchor) return
    const width = Math.min(px(WIDTH), window.innerWidth - EDGE * 2)
    const left = Math.min(Math.max(anchor.right - width, EDGE), window.innerWidth - width - EDGE)
    const below = window.innerHeight - anchor.bottom - EDGE - 8
    const above = anchor.top - EDGE - 8
    setPlace(below >= 200 || below >= above
      ? { left, top: anchor.bottom + 8, maxHeight: Math.max(120, below), width }
      : { left, bottom: window.innerHeight - anchor.top + 8, maxHeight: Math.max(120, above), width })
  }, [])

  useLayoutEffect(() => { if (open) { lifted(panel.current); measure() } else setPlace(null) }, [open, measure])

  useEffect(() => {
    if (!open) return
    const away = (event: PointerEvent) => {
      const node = event.target as Node
      if (!panel.current?.contains(node) && !trigger.current?.contains(node)) setOpen(false)
    }
    const key = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      // Only this note closes; menus or popovers around it stay open until the next Escape.
      event.preventDefault()
      event.stopPropagation()
      setOpen(false)
      trigger.current?.focus()
    }
    const move = (event: Event) => { if (!panel.current?.contains(event.target as Node)) measure() }
    document.addEventListener('pointerdown', away)
    document.addEventListener('keydown', key, true)
    window.addEventListener('resize', measure)
    window.addEventListener('scroll', move, true)
    return () => {
      document.removeEventListener('pointerdown', away)
      document.removeEventListener('keydown', key, true)
      window.removeEventListener('resize', measure)
      window.removeEventListener('scroll', move, true)
    }
  }, [open, measure])

  return <span className={`help-pop ${className}`.trim()}>
    <button ref={trigger} type="button" className="help-btn" data-tip={open ? undefined : label} aria-label={label}
      aria-expanded={open} aria-controls={open ? id : undefined} aria-haspopup="dialog" onClick={() => setOpen(!open)}>
      <StudioIcon name={icon} size={16} />
    </button>
    {open && createPortal(
      <div ref={panel} id={id} popover="manual" className="help-panel" role="dialog" aria-label={label}
        style={{ left: place?.left ?? 0, top: place?.top, bottom: place?.bottom, maxHeight: place?.maxHeight, width: place?.width ?? WIDTH, visibility: place ? 'visible' : 'hidden' }}>
        {children}
      </div>, layerOf(trigger.current))}
  </span>
}
