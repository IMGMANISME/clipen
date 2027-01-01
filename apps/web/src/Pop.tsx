import { px } from './size'
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent, ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { layerOf, lifted } from './HelpPopover'

const EDGE = 12
type Place = { left: number; top?: number; bottom?: number; maxHeight: number }

/**
 * A button and the small panel it opens. The panel hangs over everything, on the side of the button that has room, and closes
 * on Escape (focus goes back to the button), on a press outside, and when what is in it says so.
 */
export function Pop({ label, face, width, end, className = '', panelClass = '', disabled, tip, onOpen, children }: {
  /** What the button is called for whoever cannot see its face. */
  label: string
  face: ReactNode
  width: number
  /** Lines up with the right end of the button instead of its left. */
  end?: boolean
  className?: string
  panelClass?: string
  disabled?: boolean
  tip?: string
  onOpen?: () => void
  children: (close: (focus?: boolean) => void) => ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [place, setPlace] = useState<Place | null>(null)
  const button = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const id = useId()
  const close = useCallback((focus = true) => { setOpen(false); if (focus) button.current?.focus() }, [])

  const measure = useCallback(() => {
    const at = button.current?.getBoundingClientRect()
    if (!at) return
    const wide = Math.min(px(width), window.innerWidth - EDGE * 2)
    const left = Math.min(Math.max(end ? at.right - wide : at.left, EDGE), window.innerWidth - wide - EDGE)
    const below = window.innerHeight - at.bottom - EDGE - 6, above = at.top - EDGE - 6
    const tall = panel.current?.scrollHeight ?? 0
    setPlace(below >= tall || below >= above ? { left, top: at.bottom + 6, maxHeight: Math.max(120, below) }
      : { left, bottom: window.innerHeight - at.top + 6, maxHeight: Math.max(120, above) })
  }, [width, end])
  useLayoutEffect(() => { if (open) { lifted(panel.current); measure() } else setPlace(null) }, [open, measure])

  useEffect(() => {
    if (!open) return
    const away = (event: PointerEvent) => {
      const node = event.target as Node
      if (!panel.current?.contains(node) && !button.current?.contains(node)) setOpen(false)
    }
    const key = (event: KeyboardEvent) => {
      // A window opened from it closes first.
      if (event.key !== 'Escape' || panel.current?.querySelector('dialog[open]')) return
      event.preventDefault(); event.stopPropagation()
      close()
    }
    const move = (event: Event) => { if (!panel.current?.contains(event.target as Node)) measure() }
    const grown = new ResizeObserver(() => measure())
    if (panel.current) grown.observe(panel.current)
    document.addEventListener('pointerdown', away)
    document.addEventListener('keydown', key, true)
    window.addEventListener('resize', measure)
    window.addEventListener('scroll', move, true)
    return () => {
      grown.disconnect()
      document.removeEventListener('pointerdown', away)
      document.removeEventListener('keydown', key, true)
      window.removeEventListener('resize', measure)
      window.removeEventListener('scroll', move, true)
    }
  }, [open, measure, close])
  // What is chosen now has the keyboard first.
  useEffect(() => {
    if (open) panel.current?.querySelector<HTMLElement>('[role="option"][aria-selected="true"], [role="option"], button, [tabindex="0"]')?.focus({ preventScroll: true })
  }, [open])

  return <>
    <button ref={button} type="button" className={`pop-button ${className}`.trim()} aria-label={label} aria-haspopup="dialog" aria-expanded={open} aria-controls={open ? id : undefined}
      disabled={disabled} data-tip={open ? undefined : tip} onClick={() => { if (!open) onOpen?.(); setOpen(!open) }}>{face}</button>
    {open && createPortal(<div ref={panel} id={id} popover="manual" role="dialog" aria-label={label} className={`pop-panel ${panelClass}`.trim()}
      style={{ width: `min(${width / 16}rem, 100vw - ${EDGE * 2}px)`, left: place?.left ?? 0, top: place?.top, bottom: place?.bottom, maxHeight: place?.maxHeight, visibility: place ? 'visible' : 'hidden' }}>{children(close)}</div>, layerOf(button.current))}
  </>
}

/** Up, down, Home and End among the choices of a list. */
export function listKeys(event: ReactKeyboardEvent<HTMLElement>, choices = '[role="option"], [role="tab"]') {
  const all = [...event.currentTarget.querySelectorAll<HTMLElement>(choices)]
  const at = all.indexOf(event.target as HTMLElement)
  const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: all.length - 1 }[event.key]
  if (at < 0 || to === undefined) return
  event.preventDefault()
  all[Math.max(0, Math.min(all.length - 1, to))].focus()
}
