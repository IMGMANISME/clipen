/** What a person did to a component by hand, told in one line for the AI that is asked to take it from there. */
import type { MovedByHand } from './api'

type Say = (zh: string, en: string) => string
const near = (a: readonly number[], b: readonly number[]) => a.every((n, i) => Math.round(n) === Math.round(b[i]))
const seconds = (frames: number, fps: number) => String(Math.round(frames / fps * 10) / 10)

/** Whether an AI can take it from there: it is still in the film, and something of it was changed. */
export const tunable = (one: MovedByHand) => !one.gone && !one.sound && !one.order && Boolean(one.from || one.when || one.style)

/** From what to what, one by one. */
export function handFacts(one: MovedByHand, fps: number, t: Say): string[] {
  const { type = {}, words = {}, scale, colours = {} } = one.style ?? {}, at = (n: readonly number[]) => `X ${Math.round(n[0])}, Y ${Math.round(n[1])}`, some: string[] = []
  if (one.from && one.to && !near(one.from, one.to)) {
    // Made larger around a place in it, its corner stands elsewhere than where it was moved: what is said is what the page shows.
    const [size = 1, x = 0, y = 0] = scale ?? [], there = [x + (one.from[0] - x) * size + one.to[0] - one.from[0], y + (one.from[1] - y) * size + one.to[1] - one.from[1]]
    some.push(t(`位置 ${at(one.from)} → ${at(there)}`, `place ${at(one.from)} → ${at(there)}`))
  }
  if (scale?.length && Math.abs(scale[0] - 1) > 0.004) some.push(t(`縮放 100% → ${Math.round(scale[0] * 100)}%`, `scale 100% → ${Math.round(scale[0] * 100)}%`))
  for (const [was, is] of Object.entries(colours)) some.push(t(`顏色 ${was} → ${is}`, `colour ${was} → ${is}`))
  if (one.when) {
    const [was, is] = one.when, said = [seconds(was[0], fps), seconds(is[0], fps), seconds(was[1], fps), seconds(is[1], fps)]
    if (was[0] !== is[0]) some.push(t(`開始 ${said[0]} → ${said[1]} 秒`, `start ${said[0]} → ${said[1]} s`))
    if (was[1] !== is[1]) some.push(t(`長度 ${said[2]} → ${said[3]} 秒`, `length ${said[2]} → ${said[3]} s`))
  }
  for (const [was, is] of Object.entries(words)) some.push(t(`文字「${was.slice(0, 30)}」→「${is.slice(0, 30)}」`, `words “${was.slice(0, 30)}” → “${is.slice(0, 30)}”`))
  const letters = ({ font, size, colour, weight }: { font?: string; size?: number; colour?: string; weight?: number }) => [
    ...(font ? [t(`字型 ${font}`, `font ${font}`)] : []), ...(size ? [t(`字級 ${size} 倍`, `letters ${size}×`)] : []), ...(colour ? [t(`字色 ${colour}`, `letters ${colour}`)] : []), ...(weight ? [t(`粗細 ${weight}`, `weight ${weight}`)] : [])]
  some.push(...letters(type))
  for (const part of Object.values(type.parts ?? {})) {
    const own = [...(part.by ? [t(`往右 ${Math.round(part.by[0])}、往下 ${Math.round(part.by[1])}`, `${Math.round(part.by[0])} right and ${Math.round(part.by[1])} down`)] : []), ...letters(part)]
    if (own.length) some.push(t(`其中一部分${own.join('、')}`, `a part of it ${own.join(', ')}`))
  }
  return some
}

/** The note: what was changed on its first line, and under it whatever the person wrote there themselves. */
export function handNote(name: string, facts: readonly string[], before: string | undefined, t: Say): string {
  const first = facts.length ? t(`我調了「${name}」：${facts.join('、')}。以這個為準再微調，不要改回去。`, `I adjusted “${name}”: ${facts.join(', ')}. Refine it from here; do not change it back.`)
    : t(`「${name}」：以現在的樣子為準再微調。`, `“${name}”: refine it from how it is now.`)
  const own = before?.split('\n').slice(1).join('\n').trim()
  return (own ? `${first}\n${own}` : first).slice(0, 2000)
}

/** One component has one such note, whatever version it is in. */
export function handNoteId(one: { name: string; shot?: string | null }): string {
  let a = 0x811c9dc5, b = 0x1b873593
  for (const letter of new TextEncoder().encode(`${one.shot ?? ''}\n${one.name}`)) { a = Math.imul(a ^ letter, 0x01000193) >>> 0; b = Math.imul(b ^ letter, 0x85ebca6b) >>> 0 }
  return `hand-${a.toString(16).padStart(8, '0')}${b.toString(16).padStart(8, '0')}`
}
