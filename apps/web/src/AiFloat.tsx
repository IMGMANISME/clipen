import { useEffect, useRef } from 'react'
import type { ReactNode, RefObject } from 'react'
import { lastSign, tempoAt } from './aiMotion'
import type { ProductionProgress } from './productionStages'
import { EASE, calm } from './motion'

/** The picture the AI has its hands on: lifted off the page, with a green light behind it. The light says one thing only,
 * that the AI is at work, so it follows its real signs of life (useTempo) and flares each time it does something (`beat`). */
export function AiFloat({ beat, children }: { beat: string | number; children: ReactNode }) {
  const glow = useRef<HTMLSpanElement>(null)
  const lift = useRef<HTMLDivElement>(null)
  const last = useRef(beat)
  useEffect(() => {
    if (last.current === beat || calm()) return
    last.current = beat
    glow.current?.animate([{ opacity: 1 }, {}], { duration: 1100, easing: EASE })
    lift.current?.animate([{ transform: 'none' }, { transform: 'translateY(-8px)', offset: .3 }, { transform: 'none' }], { duration: 1100, easing: EASE })
  }, [beat])
  return <div className="ai-float">
    <span className="ai-glow" ref={glow} aria-hidden="true" />
    <div className="ai-lift" ref={lift}>{children}</div>
  </div>
}

/** Marks the page with how the AI is doing (data-ai), once a second, without drawing the page again. */
export function useTempo(box: RefObject<HTMLElement | null>, progress: ProductionProgress | null | undefined, active: boolean) {
  const last = lastSign(progress)
  useEffect(() => {
    const element = box.current
    if (!element || !active) return
    const read = () => { element.dataset.ai = tempoAt(last, Date.now()) }
    read()
    const timer = window.setInterval(read, 1000)
    return () => { window.clearInterval(timer); delete element.dataset.ai }
  }, [box, last, active])
}
