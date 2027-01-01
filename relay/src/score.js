// How well an AI works with Clipen's tools, 0 to 100, from what Clipen counted (src/clipen/onefilm/reckoning.py). It is there
// to see what to mend in the tools and the Skills, and says nothing of whether the films are any good.
//
// Only half of what was meant to be: "used rightly". Whether the tools were taken far can no longer be told, now that no AI
// writes a plan to hold a film against; what a film holds stands beside the score as facts. "Every call came to something"
// is the same as "right the first time" in the new way of editing, so it stays empty and has no weight.
export const THINGS = [
  { key: 'right_first', weight: 35, name: '工具一次就用對', less: '工具用錯，要重來' },
  { key: 'not_again', weight: 10, name: '同一個錯沒有再犯', less: '同一個錯又犯' },
  { key: 'looked', weight: 5, name: '改完有再看', less: '改完沒再看' },
  { key: 'warning_answered', weight: 5, name: '交片前的提醒有處理', less: '交片前的提醒沒處理' },
]
export const AIS = [['claude', 'Claude'], ['codex', 'Codex'], ['antigravity', 'Gemini']]

/** {points, lines: [{name, share, lost}]} of {right_first, not_again, looked, warning_answered}, each 0 to 1. What never came
 *  up is left out and the rest makes up the whole; with less than half of it there is no score. */
export function score(use) {
  const known = THINGS.filter((one) => typeof use[one.key] === 'number'), whole = known.reduce((sum, one) => sum + one.weight, 0)
  const enough = whole * 2 >= THINGS.reduce((sum, one) => sum + one.weight, 0)
  const lines = THINGS.map((one) => {
    const share = known.includes(one) ? Math.min(1, Math.max(0, use[one.key])) : null
    return { name: one.name, less: one.less, share, lost: share === null || !enough ? 0 : (100 * one.weight * (1 - share)) / whole }
  })
  return { points: enough ? Math.round(100 - lines.reduce((sum, one) => sum + one.lost, 0)) : null, lines }
}

const byVersion = (a, b) => String(b).localeCompare(String(a), 'en', { numeric: true })
const same = (a, b) => ['ai', 'model', 'effort', 'clipen'].every((name) => (a[name] ?? null) === (b[name] ?? null))

/** One entry for each AI, model, effort and version of Clipen: the newest version first, and the most computers. */
export const scored = ({ use, facts, kit }) =>
  use
    .filter((one) => AIS.some(([ai]) => ai === one.ai))
    .map((one) => {
      const found = facts.find((row) => same(row, one)) ?? null
      return { ...one, ...score(one), name: AIS.find(([ai]) => ai === one.ai)[1], facts: found, kit: found ? kit.filter((row) => same(row, one)).map((row) => ({ name: row.name, each: row.many / found.films })) : [] }
    })
    .sort((a, b) => byVersion(a.clipen, b.clipen) || b.computers - a.computers || b.films - a.films)
