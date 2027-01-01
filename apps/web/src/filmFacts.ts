import type { FilmEdit, FilmEditChange, ShotFact } from './api'

type Say = (zh: string, en: string) => string

const times = (value: number) => String(Math.round(value * 100) / 100)
const percent = (value: number) => `${Math.round(value * 100)}%`

/** What a shot does, in one or two words: "推近", "防手震". What only steadies is not called a camera move. */
export function factName(fact: ShotFact, t: Say): string {
  switch (fact.is) {
    case 'zoom': return fact.to! > fact.from! ? t('推近', 'Push in') : fact.to! < fact.from! ? t('拉遠', 'Pull out') : t('推近再拉遠', 'In and out')
    case 'slide': return t('平移', 'Pan')
    case 'closer': return t('放大', 'Closer')
    case 'turn': return fact.least === fact.most ? t('斜放', 'Tilted') : t('旋轉', 'Turn')
    case 'shake': return t('手持晃動', 'Hand shake')
    case 'steady': return t('防手震', 'Steadied')
    case 'hold': return t('定住主體', 'Held in place')
    case 'depth': return t('景深', 'Depth')
    case 'still': return t('停格', 'Freeze')
    case 'speed': return fact.least !== fact.most ? t('變速', 'Speed change') : fact.from! < 1 ? t('慢動作', 'Slow') : t('加快', 'Fast')
    case 'look': return t('調色', 'Look')
    default: return t('運鏡', 'Camera')
  }
}

/** The same with how much: "從 1 推近到 1.15 倍", "防手震 80%". */
export function factText(fact: ShotFact, t: Say): string {
  const name = factName(fact, t)
  switch (fact.is) {
    case 'zoom': return fact.from === fact.to ? t(`${name}，最多 ${times(fact.most!)} 倍`, `${name}, up to ${times(fact.most!)}×`)
      : t(`從 ${times(fact.from!)} ${name}到 ${times(fact.to!)} 倍`, `${name}, ${times(fact.from!)} to ${times(fact.to!)}×`)
    case 'closer': return t(`放大 ${times(fact.by!)} 倍，不動`, `${times(fact.by!)}× closer, still`)
    case 'slide': {
      const [across, down] = [Math.abs(fact.x![1] - fact.x![0]), Math.abs(fact.y![1] - fact.y![0])]
      const ways = [across > 0.001 && t(`左右 ${percent(across)}`, `${percent(across)} across`), down > 0.001 && t(`上下 ${percent(down)}`, `${percent(down)} down`)].filter(Boolean)
      return ways.length ? t(`平移 ${ways.join('、')}`, `Pan ${ways.join(', ')}`) : t('平移再回來', 'Pan and back')
    }
    case 'turn': return fact.least === fact.most ? t(`斜 ${times(fact.from!)} 度`, `Tilted ${times(fact.from!)}°`) : t(`旋轉 ${times(fact.most! - fact.least!)} 度`, `Turns ${times(fact.most! - fact.least!)}°`)
    case 'shake': case 'steady': case 'depth': return `${name} ${percent(fact.by!)}`
    case 'speed': return fact.least !== fact.most ? t(`速度 ${times(fact.least!)} 到 ${times(fact.most!)} 倍`, `Speed ${times(fact.least!)} to ${times(fact.most!)}×`) : t(`速度 ${times(fact.from!)} 倍`, `Speed ${times(fact.from!)}×`)
    default: return name
  }
}

const quoted = (one: { name?: string; text?: string }, t: Say) => t(`「${one.text || one.name || '元件'}」`, `“${one.text || one.name || 'component'}”`)
const FACTS = new Set<string>(['zoom', 'slide', 'closer', 'turn', 'shake', 'steady', 'hold', 'depth', 'still', 'speed', 'camera'])

/** One change, from what it was to what it is. */
export function editText(change: FilmEditChange, t: Say): string {
  const arrow = (was: string, now: string) => `${was} → ${now}`
  switch (change.what) {
    case 'shot': return change.is === 'new' ? t('新加的鏡頭', 'A new shot') : t('拿掉了', 'Taken out')
    case 'layer': {
      if (change.is === 'new') return t(`加了${quoted(change, t)}`, `Added ${quoted(change, t)}`)
      if (change.is === 'gone') return t(`拿掉${quoted(change, t)}`, `Took out ${quoted(change, t)}`)
      if (change.of?.includes('words')) return arrow(quoted({ text: change.was, name: change.name }, t), quoted(change, t))
      const names = { words: t('文字', 'words'), from: t('時間', 'time'), seconds: t('時間', 'time'), by_hand: t('位置', 'place'), place: t('位置', 'place'), drawing: t('畫法', 'drawing') }
      return t(`改了${quoted(change, t)}的${[...new Set(change.of?.map((one) => names[one]))].join('、')}`, `Changed ${quoted(change, t)}: ${[...new Set(change.of?.map((one) => names[one]))].join(', ')}`)
    }
    case 'footage': return change.was[0] === change.now[0] ? t(`同一段毛片，從 ${times(change.was[1] ?? 0)} 秒改成 ${times(change.now[1] ?? 0)} 秒開始`, `Same clip, from ${times(change.now[1] ?? 0)} s instead of ${times(change.was[1] ?? 0)} s`) : t('換了一段毛片', 'Another clip')
    case 'seconds': return t(`長度 ${arrow(times(change.was), times(change.now))} 秒`, `Length ${arrow(times(change.was), times(change.now))} s`)
    case 'sound': return t(`原音 ${arrow(percent(change.was), percent(change.now))}`, `Its sound ${arrow(percent(change.was), percent(change.now))}`)
    case 'look': return change.was && change.now ? t('調色改了', 'Look changed') : change.now ? t('加了調色', 'Look added') : t('拿掉調色', 'Look taken out')
    case 'join': return change.was && change.now ? t('接法改了', 'Join changed') : change.now ? t('加了接法', 'Join added') : t('改成直接切', 'Now a plain cut')
    case 'music': return t('配樂改了', 'Music changed')
    case 'sounds': return t('聲音改了', 'Sounds changed')
    case 'captions': return t('講話字幕改了', 'Captions changed')
    case 'style': return t('共用的字和動畫改了', 'Shared type or animation changed')
    case 'film_look': return t('整支片的調色改了', 'Look of the whole film changed')
    case 'order': return t('鏡頭的順序改了', 'Order of the shots changed')
    default: {
      const { was, now } = change as { was: ShotFact | null; now: ShotFact | null }
      return was && now ? arrow(factText(was, t), factText(now, t)) : now ? t(`加了：${factText(now, t)}`, `Added: ${factText(now, t)}`) : t(`拿掉：${factText(was!, t)}`, `Taken out: ${factText(was!, t)}`)
    }
  }
}

export const editPlace = (edit: FilmEdit, t: Say) => edit.shot === null ? t('整支', 'Whole film') : edit.gone ? t(`原本第 ${edit.n} 顆`, `Was shot ${edit.n}`) : t(`第 ${edit.n} 顆`, `Shot ${edit.n}`)

/** How a note about something begins: which it is and when it is there, so that the AI knows and the person sees it. */
export function noteSeed(about: { label: string; start: number; end: number; shot: number | null }, clock: (seconds: number) => string, t: Say): string {
  const when = `${clock(about.start)}–${clock(about.end)}`
  return about.shot ? t(`第 ${about.shot} 顆鏡頭（${when}）的「${about.label}」：`, `Shot ${about.shot} (${when}), “${about.label}”: `) : t(`${when} 的「${about.label}」：`, `${when}, “${about.label}”: `)
}
/** Whether a note says nothing yet but what it is about. */
export const onlySeed = (note: string) => /[」”][：:]\s*$/.test(note)

/** What of a shot's own effects, or which component, is different since the AI's last change. */
export function changedHere(edits: readonly FilmEdit[] | undefined, one: { kind: string; shot?: string; name: string }): FilmEditChange[] {
  const own = (edits ?? []).find((edit) => !edit.gone && edit.shot === (one.shot ?? null))?.changes ?? []
  if (one.kind === 'shot') return own.filter((change) => FACTS.has(change.what) || change.what === 'look')
  if (one.kind === 'join') return own.filter((change) => change.what === 'join')
  if (one.kind === 'music') return own.filter((change) => change.what === 'music')
  if (one.kind === 'voice' || one.kind === 'effect') return (edits ?? []).find((edit) => edit.shot === null)?.changes.filter((change) => change.what === 'sounds') ?? []
  if (one.kind === 'caption') return own.filter((change) => change.what === 'captions')
  return own.filter((change) => change.what === 'layer' && 'name' in change && change.name === one.name)
}
