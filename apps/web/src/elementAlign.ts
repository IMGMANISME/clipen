/** Lining up what is moved over the picture: the picture's middle and edges, its safe area, and the other things in it. */

export type Box = [number, number, number, number]
export type Guide = { axis: 'x' | 'y'; at: number; kind: 'middle' | 'edge' | 'safe' | 'other' }

/** How much of the picture may be cut off by a screen, on every side. */
export const SAFE = 0.05

type Mark = { at: number; kind: Guide['kind']; middle: boolean }

function marks(size: number, others: ReadonlyArray<[number, number]>): Mark[] {
  return [
    { at: size / 2, kind: 'middle', middle: true },
    { at: 0, kind: 'edge', middle: false }, { at: size, kind: 'edge', middle: false },
    { at: Math.round(size * SAFE), kind: 'safe', middle: false }, { at: Math.round(size * (1 - SAFE)), kind: 'safe', middle: false },
    ...others.flatMap(([start, length]): Mark[] => [
      { at: start + length / 2, kind: 'other', middle: true },
      { at: start, kind: 'other', middle: false }, { at: start + length, kind: 'other', middle: false },
    ]),
  ]
}

/** Where a stretch comes to lie when what is near pulls it: middles line up with middles, edges with edges. */
function pull(start: number, length: number, all: readonly Mark[], near: number): { start: number; at: number[] } {
  let best: number | null = null
  for (const mark of all) for (const own of mark.middle ? [length / 2] : [0, length]) {
    const by = mark.at - (start + own)
    if (Math.abs(by) <= near && (best === null || Math.abs(by) < Math.abs(best))) best = by
  }
  const to = start + (best ?? 0)
  return { start: to, at: best === null ? [] : all.filter((mark) => (mark.middle ? [length / 2] : [0, length]).some((own) => Math.abs(to + own - mark.at) < 0.51)).map((mark) => mark.at) }
}

/** near: how close, in the film's own pixels, something has to come to be pulled. 0 pulls nothing. */
export function align(box: Box, canvas: { width: number; height: number }, others: readonly Box[], near: number): { x: number; y: number; guides: Guide[] } {
  const across = marks(canvas.width, others.map(([x, , w]) => [x, w])), down = marks(canvas.height, others.map(([, y, , h]) => [y, h]))
  const x = near > 0 ? pull(box[0], box[2], across, near) : { start: box[0], at: [] }, y = near > 0 ? pull(box[1], box[3], down, near) : { start: box[1], at: [] }
  const guides = (axis: 'x' | 'y', at: number[], all: Mark[]): Guide[] => [...new Set(at)].map((one) => ({ axis, at: one, kind: all.find((mark) => mark.at === one)!.kind }))
  return { x: Math.round(x.start), y: Math.round(y.start), guides: [...guides('x', x.at, across), ...guides('y', y.at, down)] }
}
