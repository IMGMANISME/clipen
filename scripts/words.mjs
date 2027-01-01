// How much each file of the pages says, against what it may say (words.json). Only a new package is held up by it: nothing of this runs in
// Clipen itself. `node scripts/words.mjs` tells; `--set` takes what there is now as the measure, to be used once somebody has agreed to it.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url)), PAGES = path.join(HERE, '../apps/web/src'), MEASURE = path.join(HERE, 'words.json')
// One sentence is no longer than this, and a file grows by no more than this before somebody looks at it.
export const LONGEST = 40, ROOM = 1.05

/** A Chinese letter counts as one, and so does a run of Latin letters or digits. */
export const length = (text) => (text.replace(/\$\{[^}]*\}/g, '0').match(/[\u3400-\u9fff]|[A-Za-z0-9]+/g) ?? []).length

/** What a source says in Chinese: the first of every t('…', '…') and of every pair ['…', '…']. */
export const said = (source) => [...source.matchAll(/(?:\bt\(|\[)\s*(['`])((?:\\.|(?!\1)[^\\])*)\1\s*,\s*['"`]/g)].map((match) => match[2]).filter((text) => /[\u3400-\u9fff]/.test(text))

export function counted(folder = PAGES) {
  return Object.fromEntries(fs.readdirSync(folder).filter((name) => /\.tsx?$/.test(name)).sort().flatMap((name) => {
    const texts = said(fs.readFileSync(path.join(folder, name), 'utf8')), sum = texts.reduce((total, text) => total + length(text), 0)
    return sum ? [[name, { sum, long: texts.filter((text) => length(text) > LONGEST) }]] : []
  }))
}

/** What is too much, a line for each; a sentence that was agreed to is in the measure by its own words. */
export function tooMuch(now, measure) {
  return Object.entries(now).flatMap(([name, { sum, long }]) => {
    const may = Math.ceil((measure.files[name] ?? 0) * ROOM) + 4
    return [...(sum > may ? [`${name}：${sum} 個字，最多 ${may}`] : []), ...long.filter((text) => !measure.long.includes(text)).map((text) => `${name}：這句超過 ${LONGEST} 個字「${text}」`)]
  })
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const now = counted()
  if (process.argv[2] === '--set') {
    fs.writeFileSync(MEASURE, `${JSON.stringify({ files: Object.fromEntries(Object.entries(now).map(([name, { sum }]) => [name, sum])), long: Object.values(now).flatMap(({ long }) => long) }, null, 1)}\n`)
  } else {
    const more = tooMuch(now, JSON.parse(fs.readFileSync(MEASURE, 'utf8')))
    if (more.length) { console.error(`介面的字比說好的多，先刪短再包：\n${more.join('\n')}`); process.exit(1) }
  }
  console.error(`介面共 ${Object.values(now).reduce((total, { sum }) => total + sum, 0)} 個字`)
}
