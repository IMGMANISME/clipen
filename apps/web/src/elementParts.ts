import type { ElementLook, ElementMove, LetterStyle, LetterType } from './api'
import type { Box } from './elementAlign'

/** A component may hold more than one thing: a title with a line under it, words with an arrow. Each can be taken up by itself;
 *  0 is all of it together. What is put elsewhere by itself stands in the style of its component: type.parts[n].by. */
export const WHOLE = 0
const ZERO: [number, number] = [0, 0]

export const typeOf = (look: ElementLook, move?: ElementMove): LetterType => move?.style?.type ?? look.type ?? look.letters?.type ?? {}
/** The part that is taken up first: its words. */
export const firstPart = (look: ElementLook | null): number => look?.parts ? (look.parts.find((one) => one.kind === 'words') ?? look.parts[0]).n : WHOLE

const byOf = (type: LetterType | undefined, n: number) => type?.parts?.[n]?.by ?? ZERO
/** How many times as large it is to be, and the place that stays where it is, as told (LetterStyle). */
export const sizeOf = (look: ElementLook, move?: ElementMove): number[] => move?.style?.scale ?? look.scale ?? []
/** The colours of its design that are given another. */
export const coloursOf = (look: ElementLook, move?: ElementMove): Record<string, string> => move?.style?.colours ?? look.recoloured ?? {}
/** How much larger it is to be than the picture that was drawn of it, and the place in the picture around which. */
function grown(look: ElementLook, move?: ElementMove): { by: number; x: number; y: number } {
  const now = sizeOf(look, move), drawn = look.drawn ?? look.scale ?? [], [x = 0, y = 0] = (now.length ? now : drawn).slice(1), [dx, dy] = look.moved ?? ZERO
  return { by: (now[0] ?? 1) / (drawn[0] ?? 1), x: x + dx, y: y + dy }
}
/** Where a place or a box of the picture that was drawn of it comes to lie, as large and where a person has it. */
export function laidOut(look: ElementLook, move: ElementMove | undefined, [x, y, w, h]: Box, more: [number, number] = ZERO): Box {
  const to = grown(look, move), all = move?.by ?? ZERO, own = (look.drawn ?? look.scale)?.[0] ?? 1
  return [to.x + (x + more[0] * own - to.x) * to.by + all[0], to.y + (y + more[1] * own - to.y) * to.by + all[1], w * to.by, h * to.by]
}
/** How far a part stands from where the picture of it was drawn, before all of it is moved or made larger. */
export function apart(look: ElementLook, move: ElementMove | undefined, n: number): [number, number] {
  const now = byOf(typeOf(look, move), n), drawn = byOf(look.type, n)
  return [now[0] - drawn[0], now[1] - drawn[1]]
}
/** The same with all of it moved. */
export function partShift(look: ElementLook, move: ElementMove | undefined, n: number): [number, number] {
  const [x, y] = apart(look, move, n), all = move?.by ?? ZERO
  return [x + all[0], y + all[1]]
}
const whole = (box: Box): Box => box.map(Math.round) as Box

/** Where a component stands, or the part of it that is taken up. */
export function placeOf(look: ElementLook, move?: ElementMove, part = WHOLE): Box | null {
  if (!look.box) return null
  const one = look.parts?.find((some) => some.n === part)
  if (one) return whole(laidOut(look, move, one.box, apart(look, move, part)))
  if (look.parts && move?.style?.type.parts) {
    const boxes = look.parts.map((some) => placeOf(look, move, some.n)!)
    const x = Math.min(...boxes.map((b) => b[0])), y = Math.min(...boxes.map((b) => b[1]))
    return [x, y, Math.max(...boxes.map((b) => b[0] + b[2])) - x, Math.max(...boxes.map((b) => b[1] + b[3])) - y]
  }
  return whole(laidOut(look, move, look.box))
}

const kept = (type: LetterType): LetterType => {
  const parts = Object.fromEntries(Object.entries(type.parts ?? {}).filter(([, one]) => Object.values(one).some((v) => v !== undefined) && !(Object.keys(one).length === 1 && one.by && !one.by[0] && !one.by[1])))
  const { parts: _, ...rest } = type
  return { ...rest, ...(Object.keys(parts).length ? { parts } : {}) }
}
const same = (a: LetterType, b: LetterType) => {
  const flat = (type: LetterType) => JSON.stringify([Object.entries(type).filter(([k]) => k !== 'parts').sort(), Object.entries(type.parts ?? {}).map(([n, one]) => [n, Object.entries(one).sort()])])
  return flat(kept(a)) === flat(kept(b))
}

const flat = (some: Record<string, string>) => JSON.stringify(Object.entries(some).filter(([own, to]) => own !== to).sort())
/** The style of a component with something of it changed, or null where it is what it was. more: the style it has so far, of which its size and its colours stay. */
export function styled(look: ElementLook, type: LetterType, words: Record<string, string>, more?: LetterStyle | null): LetterStyle | null {
  const changed = Object.fromEntries(Object.entries(words).filter(([was, is]) => is !== was)), any = Object.keys(changed).length > 0
  const larger = more?.scale && Math.abs((more.scale[0] ?? 1) - (look.scale?.[0] ?? 1)) > 0.0005, other = more?.colours && flat(more.colours) !== flat(look.recoloured ?? {})
  return same(type, look.type ?? {}) && !any && !larger && !other ? null
    : { type: kept(type), ...(any ? { words: changed } : {}), ...(larger ? { scale: more!.scale } : {}), ...(other ? { colours: more!.colours } : {}) }
}
/** The same component so many times as large as it was designed, around the middle of it the first time. */
export function resized(look: ElementLook, move: ElementMove | undefined, times: number): LetterStyle | null {
  const had = sizeOf(look, move), [dx, dy] = look.moved ?? ZERO, box = look.box ?? [0, 0, 0, 0], round = (v: number) => Math.round(v * 10) / 10
  const around = had.length === 3 ? had.slice(1) : [round(box[0] + box[2] / 2 - dx), round(box[1] + box[3] / 2 - dy)]
  return styled(look, typeOf(look, move), move?.style?.words ?? {}, { ...(move?.style ?? { type: {} }), scale: [Math.max(0.05, Math.min(20, Math.round(times * 1000) / 1000)), around[0], around[1]] })
}
/** The same with one colour of its design given another. */
export const recoloured = (look: ElementLook, move: ElementMove | undefined, own: string, to: string): LetterStyle | null =>
  styled(look, typeOf(look, move), move?.style?.words ?? {}, { ...(move?.style ?? { type: {} }), colours: { ...coloursOf(look, move), [own]: to } })
/** What is changed of a component, or null where nothing is any more. */
export const tidy = (move: ElementMove): ElementMove | null => {
  const { style, when, ...place } = move
  return style || when || place.by[0] || place.by[1] ? { ...place, ...(style ? { style } : {}), ...(when ? { when } : {}) } : null
}

/** The style with one part put so far from where it was drawn. */
export function putPart(look: ElementLook, move: ElementMove | undefined, n: number, x: number, y: number): LetterStyle | null {
  const one = look.parts?.find((some) => some.n === n), type = typeOf(look, move)
  if (!one) return move?.style ?? null
  const drawn = byOf(look.type, n), at = laidOut(look, move, one.box), size = sizeOf(look, move)[0] ?? 1, round = (v: number) => Math.round(v * 10) / 10
  const by: [number, number] = [round((x - at[0]) / size + drawn[0]), round((y - at[1]) / size + drawn[1])]
  const { by: _, ...rest } = type.parts?.[n] ?? {}
  return styled(look, { ...type, parts: { ...type.parts, [n]: { ...rest, ...(by[0] || by[1] ? { by } : {}) } } }, move?.style?.words ?? {}, move?.style)
}

/** What has to be drawn anew of a style: where its parts stand needs no new picture. */
export function toDraw(look: ElementLook, move?: ElementMove): LetterStyle | null {
  if (!move?.style) return null
  const parts = Object.fromEntries([...new Set([...Object.keys(move.style.type.parts ?? {}), ...Object.keys(look.type?.parts ?? {})])].map((n) => {
    const { by: _, ...rest } = move.style!.type.parts?.[n] ?? {}, by = look.type?.parts?.[n]?.by
    return [n, { ...rest, ...(by ? { by } : {}) }]
  }))
  return styled(look, { ...move.style.type, parts }, move.style.words ?? {}, move.style)
}

/** A component as it would be with a style that is not in the film yet, from the picture that was drawn of it so. */
export const shownAs = (look: ElementLook, own?: ElementLook | null): ElementLook => own?.box ? { ...look, drawn: own.scale ?? [], box: own.box, picture: own.picture, picture_box: own.picture_box, fills: own.fills, reach: own.reach, rest: own.rest,
  // What it says is asked by what the film says, not by what is written in its place just now.
  parts: look.parts && own.parts?.map((one) => ({ ...one, texts: look.parts!.find((some) => some.n === one.n)?.texts ?? one.texts })),
  letters: look.letters && own.letters ? { ...own.letters, texts: look.letters.texts, type: look.letters.type } : look.letters } : look

/** Where in the picture a person put a component, and parts of it by themselves: the X and Y the panel shows of them. */
export type Placed = { whole?: [number, number]; parts?: Record<string, [number, number]> }
export function placedAt(shown: ElementLook, move: ElementMove): Placed | undefined {
  if (!shown.box) return undefined
  const type = typeOf(shown, move), here = placeOf(shown, move), parts = (shown.parts ?? []).filter(({ n }) => String(byOf(type, n)) !== String(byOf(shown.type, n)))
  const all: Placed = here && (move.by[0] || move.by[1]) ? { whole: [here[0], here[1]] } : {}
  return all.whole || parts.length ? { ...all, ...(parts.length ? { parts: Object.fromEntries(parts.map(({ n }) => [n, placeOf(shown, move, n)!.slice(0, 2) as [number, number]])) } : {}) } : undefined
}
/** The same places in a component that stands elsewhere, or is as large as it was not: null where it is all as they want it. */
export function putAt(shown: ElementLook, move: ElementMove, at?: Placed): ElementMove | null {
  const box = shown.box
  if (!box) return tidy({ ...move, by: [0, 0] })
  let next: ElementMove = { ...move, from: [box[0], box[1]], by: at?.whole && !shown.fills ? [at.whole[0] - box[0], at.whole[1] - box[1]] : [0, 0] }
  for (const [n, [x, y]] of Object.entries(at?.parts ?? {})) {
    const { style: _, ...place } = next, { [n]: _gone, ...parts } = typeOf(shown, next).parts ?? {}
    const style = shown.parts?.some((one) => one.n === +n) ? putPart(shown, next, +n, x, y) : styled(shown, { ...typeOf(shown, next), parts }, next.style?.words ?? {}, next.style)
    next = style ? { ...place, style } : place
  }
  return tidy(next)
}

/** What a component said and was set in, in the version something of it was changed in by hand, and where it was put. */
export type Stood = { texts: string[]; type: LetterType; scale?: number[]; colours?: Record<string, string>; drawn?: string; at?: Placed }
export const stoodAs = (look: ElementLook): Stood => ({ texts: [...new Set([...(look.letters?.texts ?? look.texts ?? []), ...(look.parts ?? []).flatMap((one) => one.texts)])], type: look.type ?? {}, scale: look.scale, colours: look.recoloured,
  drawn: JSON.stringify([look.box, [look, ...(look.parts ?? [])].map(({ letters }) => letters && [letters.font, letters.size, letters.weight, letters.colour])]) })

/** A change that was not put into the film yet, laid over the component as an AI has made it meanwhile: only what the person changed
 * is theirs, all else is as it is now. now: a text of theirs whose place says something else today; lost: one that has no place any more. */
export function rebased(move: ElementMove, was: Stood, is: Stood): { move: ElementMove | null; now: string[]; lost: string[] } {
  if (!move.style) return { move, now: [], lost: [] }
  const mine = move.style, words: Record<string, string> = {}, now: string[] = [], lost: string[] = []
  for (const [said, wanted] of Object.entries(mine.words ?? {})) {
    const at = was.texts.indexOf(said), today = is.texts.includes(said) ? said : was.texts.length === is.texts.length ? is.texts[at] : undefined
    if (today === undefined) { lost.push(wanted); continue }
    if (today !== said) now.push(today)
    if (today !== wanted) words[today] = wanted
  }
  const pick = <T extends object>(own: T, old: T, today: T): T => Object.fromEntries([...new Set([...Object.keys(own), ...Object.keys(today)])].flatMap((key) => {
    const k = key as keyof T, value = JSON.stringify(own[k]) === JSON.stringify(old[k]) ? today[k] : own[k]
    return value === undefined ? [] : [[key, value]]
  })) as T
  const { parts: ownParts = {}, ...own } = mine.type, { parts: oldParts = {}, ...old } = was.type, { parts: nowParts = {}, ...today } = is.type
  const parts = Object.fromEntries([...new Set([...Object.keys(ownParts), ...Object.keys(nowParts)])].map((n) => [n, pick(ownParts[+n] ?? {}, oldParts[+n] ?? {}, nowParts[+n] ?? {})]))
  const type = kept({ ...pick(own as LetterType, old as LetterType, today as LetterType), ...(Object.keys(parts).length ? { parts } : {}) }), any = Object.keys(words).length > 0
  // Its size and its colours are theirs as they chose them, unless they had not touched them.
  const scale = mine.scale && JSON.stringify(mine.scale) !== JSON.stringify(is.scale ?? []) ? mine.scale : undefined, colours = mine.colours && flat(mine.colours) !== flat(is.colours ?? {}) ? mine.colours : undefined
  const style = same(type, is.type) && !any && !scale && !colours ? undefined : { type, ...(any ? { words } : {}), ...(scale ? { scale } : {}), ...(colours ? { colours } : {}) }
  const { style: _, ...place } = move
  return { move: tidy({ ...place, ...(style ? { style } : {}) }), now, lost }
}

/** What was changed and not put into the film yet, in the film's next version: kept where the component is still there; of the others
 * the words that were written, or nothing. */
export function carried(moves: Record<string, ElementMove>, there: { id: string }[]): { kept: Record<string, ElementMove>; lost: string[] } {
  const ids = new Set(there.map((one) => one.id)), all = Object.entries(moves)
  return { kept: Object.fromEntries(all.filter(([id]) => ids.has(id))), lost: all.filter(([id]) => !ids.has(id)).map(([, one]) => Object.values(one.style?.words ?? {}).join(' ')) }
}
