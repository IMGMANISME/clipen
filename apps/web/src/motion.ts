import { flushSync } from 'react-dom'

/* One way of moving for the whole app: the same curve everywhere, only `transform` and `opacity`, and no movement
 * for anyone whose system asks for less of it. DESIGN.md §2 says what each move is for. */

export const EASE = 'cubic-bezier(0.22, 1, 0.36, 1)'
/** For a strip that travels a whole picture's width: it eases in as well, so it reads as one push. */
export const PUSH = 'cubic-bezier(0.6, 0, 0.2, 1)'
export const calm = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches

/** Bring something in from a little way off. */
export function arrive(element: Element | null | undefined, from: Keyframe, ms = 420, delay = 0) {
  if (!element || calm()) return
  element.animate([from, { opacity: 1, transform: 'none' }], { duration: ms, delay, easing: EASE, fill: 'backwards' })
}

const until = async (ready: () => boolean, ms: number) => {
  const end = performance.now() + ms
  while (!ready() && performance.now() < end) await new Promise((done) => window.setTimeout(done, 12))
}

/** Which way a page turns: into a project (its card grows into the page), back out to that card, or along the steps. */
export type Turn = 'open' | 'close' | 'next' | 'back'
const cardOf = (projectId?: string) => projectId ? document.querySelector(`.work[data-project="${CSS.escape(projectId)}"]`) : null

/** Change page. The bar at the top stays still, so it reads as moving on and never as a reload. */
export function turnPage(turn: Turn, change: () => void, projectId?: string) {
  const root = document.documentElement
  if (calm() || typeof document.startViewTransition !== 'function' || root.dataset.turn) { change(); return }
  root.dataset.turn = turn
  if (turn === 'open') cardOf(projectId)?.classList.add('is-turning')
  const done = () => { document.querySelectorAll('.is-turning').forEach((card) => card.classList.remove('is-turning')); delete root.dataset.turn }
  const view = document.startViewTransition(async () => {
    flushSync(change)
    document.querySelectorAll('.is-turning').forEach((card) => card.classList.remove('is-turning'))
    // A page that needs a moment for its first reading is waited for, but never long enough to be felt.
    await until(() => turn === 'close' ? Boolean(cardOf(projectId)) : !document.querySelector('.skeleton-panel'), 160)
    if (turn === 'close') cardOf(projectId)?.classList.add('is-turning')
  })
  view.finished.then(done, done)
}

const LISTS = '.works-grid, .media-bin-grid'
const FLOATS = '.pop-panel, .rv-menu-panel, .nle-menu, .rv-toast'
const GROUPS = '[role=radiogroup], .rv-tabs, .media-bin-tabs, .language-switch, [role=group]'
const picked = (group: Element) => group.querySelector<HTMLElement>('[aria-checked=true], [aria-selected=true], [aria-pressed=true], input:checked + *')

/** What every page shares: lists that let go of a card close up instead of jumping, a chosen frame slides to the next
 * choice, and a menu that closes leaves instead of vanishing. */
export function startMotion(app: HTMLElement) {
  const places = new WeakMap<Element, { x: number; y: number }>()
  const known = new WeakSet<Element>()
  const floats = new WeakMap<Element, DOMRect>()
  const spot = (element: Element) => ({ x: (element as HTMLElement).offsetLeft, y: (element as HTMLElement).offsetTop })
  const settle = () => app.querySelectorAll(LISTS).forEach((list) => { known.add(list); for (const card of list.children) places.set(card, spot(card)) })
  window.addEventListener('resize', settle)

  new MutationObserver((records) => {
    if (calm()) { settle(); return }
    for (const record of records) {
      for (const node of record.addedNodes) if (node instanceof Element) {
        for (const float of [node, ...node.querySelectorAll(FLOATS)]) if (float.matches(FLOATS)) requestAnimationFrame(() => floats.set(float, float.getBoundingClientRect()))
      }
      for (const node of record.removedNodes) if (node instanceof HTMLElement && floats.has(node)) leave(node, floats.get(node)!)
    }
    for (const list of app.querySelectorAll(LISTS)) {
      const first = !known.has(list)
      let fresh = 0
      known.add(list)
      for (const card of list.children) {
        const now = spot(card), was = places.get(card)
        places.set(card, now)
        // Coming back to a page, its cards are already where they belong.
        if (!was) { if (!document.documentElement.dataset.turn) arrive(card, { opacity: 0, transform: first ? 'translateY(18px)' : 'scale(0.94)' }, 420, Math.min(fresh++, 11) * 34) }
        else if (was.x !== now.x || was.y !== now.y) card.animate([{ transform: `translate(${was.x - now.x}px, ${was.y - now.y}px)` }, { transform: 'none' }], { duration: 420, easing: EASE })
      }
    }
  }).observe(app, { childList: true, subtree: true })

  window.addEventListener('click', (event) => {
    const group = event.target instanceof Element ? event.target.closest(GROUPS) : null
    const was = group && !calm() ? picked(group) : null
    if (!group || !was) return
    const from = was.getBoundingClientRect()
    requestAnimationFrame(() => {
      const now = picked(group)
      if (!now || now === was) return
      const to = now.getBoundingClientRect(), frame = document.createElement('span')
      frame.className = 'motion-glide'
      Object.assign(frame.style, { left: `${to.left}px`, top: `${to.top}px`, width: `${to.width}px`, height: `${to.height}px` })
      document.body.append(frame)
      const gone = () => frame.remove()
      frame.animate([{ transform: `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width}, ${from.height / to.height})` },
        { transform: 'none', offset: .8 }, { transform: 'none', opacity: 0 }], { duration: 340, easing: EASE }).finished.then(gone, gone)
    })
  }, true)
}

function leave(element: HTMLElement, box: DOMRect) {
  const ghost = element.cloneNode(true) as HTMLElement
  ghost.classList.add('motion-ghost')
  ghost.setAttribute('aria-hidden', 'true'); ghost.inert = true
  Object.assign(ghost.style, { animation: 'none', inset: 'auto', left: `${box.left}px`, top: `${box.top}px`, width: `${box.width}px`, transform: 'none' })
  document.body.append(ghost)
  const gone = () => ghost.remove()
  ghost.animate({ opacity: [1, 0], transform: ['none', 'translateY(-6px)'] }, { duration: 140, easing: EASE, fill: 'forwards' }).finished.then(gone, gone)
}
