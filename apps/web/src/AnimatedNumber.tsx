import { useEffect, useRef, useState } from 'react'

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/**
 * Smoothly rolls a numeric counter from 0 (on first appearance) or its previous value
 * to the target value using a fast darkroom ease-out curve (240ms), while respecting
 * prefers-reduced-motion.
 */
export function AnimatedNumber({
  value,
  duration = 240,
  format = (n: number) => Math.round(n).toLocaleString(),
  className,
}: {
  value: number
  duration?: number
  format?: (n: number) => string
  className?: string
}) {
  const reduced = prefersReducedMotion()
  const [shown, setShown] = useState(() => (reduced ? value : 0))
  const currentRef = useRef(reduced ? value : 0)

  useEffect(() => {
    if (prefersReducedMotion() || !Number.isFinite(value)) {
      currentRef.current = value
      setShown(value)
      return
    }
    const from = currentRef.current
    const delta = value - from
    if (delta === 0) {
      setShown(value)
      return
    }
    let raf = 0
    const start = performance.now()
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / duration)
      // Mirrors cubic-bezier(0.22, 1, 0.36, 1): fast start, crisp deceleration, zero overshoot
      const eased = 1 - Math.pow(1 - progress, 4)
      const next = progress >= 1 ? value : from + delta * eased
      currentRef.current = next
      setShown(next)
      if (progress < 1) raf = window.requestAnimationFrame(tick)
    }
    raf = window.requestAnimationFrame(tick)
    return () => window.cancelAnimationFrame(raf)
  }, [value, duration])

  return <span className={className ? `animated-num ${className}` : 'animated-num'}>{format(shown)}</span>
}
