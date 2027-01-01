import { t } from './i18n'
import type { EditAgentTimeline } from './api'
import { clips } from './reviewModel'

/** How one shot becomes the next, as it is kept on the second of the two. */
export type JoinSettings = Record<string, unknown> & { pieces?: Record<string, unknown>; bend?: Record<string, unknown> }
/** A join opened to be changed by hand: the shot before the cut, the cut itself, and its settings now and as saved. */
export type JoinEdit = { from: string; to: string; cut: number; settings: JoinSettings; saved: JoinSettings; at: number }

export const JOIN_EFFECT = 'video.join'

/** The cuts of a film that have something made of them: [{id: the shot after it, at: frame}]. */
export function joinsOf(timeline: EditAgentTimeline): { id: string; at: number }[] {
  return clips(timeline).slice(1).flatMap((item) => item.effects?.some((e) => e.effect_id === JOIN_EFFECT) ? [{ id: item.item_id, at: item.start_frame }] : [])
}

export function openJoin(timeline: EditAgentTimeline, id: string): JoinEdit | null {
  const shots = clips(timeline), index = shots.findIndex((item) => item.item_id === id)
  const kept = shots[index]?.effects?.find((e) => e.effect_id === JOIN_EFFECT)?.parameters as JoinSettings | undefined
  if (index < 1 || !kept) return null
  return { from: shots[index - 1].item_id, to: id, cut: shots[index].start_frame, settings: structuredClone(kept), saved: kept, at: .5 }
}

/** What can be turned, with where it starts from when nothing is set. group: kept inside pieces or bend. */
export type Knob = { key: string; group?: 'pieces' | 'bend'; label: string; min: number; max: number; step: number; usual: number }

const NEEDS_A_THING = ['inside', 'behind', 'passed', 'become']

/** The ways a cut can open. Those that go by a marked thing can be kept, not chosen here: only the AI marks things. */
export function ways(edit: JoinEdit): { value: string; label: string }[] {
  const all: [string, string][] = [
    ['cut', t('移動中直接換', 'Change while moving')], ['fade', t('慢慢換', 'Fade')], ['sweep', t('一條邊掃過去', 'An edge sweeps across')], ['light', t('從亮的地方透出來', 'Through the light')],
    ['pieces', t('分成一塊一塊', 'In pieces')], ['peel', t('像紙一樣掀開', 'Peeled off')],
    ['inside', t('從某個東西裡面打開', 'Out of a thing')], ['behind', t('從某個東西後面換', 'Behind a thing')], ['passed', t('某個東西經過就換', 'As a thing goes by')], ['become', t('一個東西變成另一個', 'One thing becomes another')],
  ]
  const now = edit.settings.open ?? 'cut'
  return all.filter(([value]) => value === now || value === edit.saved.open || !NEEDS_A_THING.includes(value)).map(([value, label]) => ({ value, label }))
}

export function knobs(settings: JoinSettings): Knob[] {
  const open = settings.open ?? 'cut', bend = settings.bend ?? {}
  const waves = Number(bend.wave ?? 0) > 0
  return [
    { key: 'seconds', label: t('多長（秒）', 'How long (s)'), min: .1, max: 2, step: .05, usual: .6 },
    { key: 'zoom', label: t('往前推／往後退', 'In / out'), min: .3, max: 4, step: .05, usual: 1 },
    { key: 'x', label: t('左右移動', 'Sideways'), min: -2, max: 2, step: .05, usual: 0 },
    { key: 'y', label: t('上下移動', 'Up and down'), min: -2, max: 2, step: .05, usual: 0 },
    { key: 'turn', label: t('轉動（度）', 'Turn (degrees)'), min: -180, max: 180, step: 1, usual: 0 },
    { key: 'snap', label: t('力道集中在換的那一刻', 'Force at the cut'), min: 0, max: 1, step: .05, usual: .5 },
    ...(['sweep', 'peel', 'pieces'].includes(String(open)) || waves ? [{ key: 'angle', label: t('方向（度）', 'Direction (degrees)'), min: -180, max: 180, step: 5, usual: 0 }] : []),
    ...(['sweep', 'light', 'inside', 'behind', 'passed', 'become'].includes(String(open)) ? [{ key: 'soft', label: t('邊緣柔軟', 'Soft edge'), min: 0, max: 1, step: .05, usual: .15 }] : []),
    ...(open === 'pieces' ? ([
      { key: 'across', label: t('橫的幾塊', 'Pieces across'), min: 1, max: 24, step: 1, usual: 6 },
      { key: 'down', label: t('直的幾塊', 'Pieces down'), min: 1, max: 16, step: 1, usual: 4 },
      { key: 'uneven', label: t('整齊到碎裂', 'Even to broken'), min: 0, max: 1, step: .05, usual: 0 },
      { key: 'x', label: t('每塊左右飛多遠', 'Each goes sideways'), min: -3, max: 3, step: .05, usual: 0 },
      { key: 'y', label: t('每塊上下飛多遠', 'Each goes up or down'), min: -3, max: 3, step: .05, usual: 0 },
      { key: 'apart', label: t('往外散開', 'Apart'), min: -1, max: 4, step: .1, usual: 0 },
      { key: 'fall', label: t('往下掉', 'Falling'), min: -3, max: 3, step: .1, usual: 0 },
      { key: 'turn', label: t('每塊轉動（度）', 'Each turns (degrees)'), min: -720, max: 720, step: 5, usual: 0 },
      { key: 'tip_x', label: t('前後翻（度）', 'Tips forward (degrees)'), min: -180, max: 180, step: 5, usual: 0 },
      { key: 'tip_y', label: t('左右翻（度）', 'Tips sideways (degrees)'), min: -180, max: 180, step: 5, usual: 0 },
      { key: 'size', label: t('最後的大小', 'Size at the end'), min: 0, max: 4, step: .05, usual: 1 },
      { key: 'each', label: t('一塊接一塊', 'One after another'), min: 0, max: .9, step: .05, usual: .4 },
      { key: 'vary', label: t('每塊不一樣', 'Each its own way'), min: 0, max: 1, step: .05, usual: 0 },
    ] satisfies Knob[]).map((knob) => ({ ...knob, group: 'pieces' as const })) : []),
    ...(open === 'peel' ? [{ key: 'round', group: 'bend' as const, label: t('捲得多寬', 'How wide it rolls'), min: .02, max: 1.2, step: .02, usual: .16 }] : []),
    { key: 'wave', group: 'bend', label: t('波浪', 'Waves'), min: 0, max: 1, step: .05, usual: 0 },
    ...(waves ? [{ key: 'waves', group: 'bend' as const, label: t('幾個波', 'How many waves'), min: .25, max: 10, step: .25, usual: 2 }] : []),
    { key: 'twist', group: 'bend', label: t('扭轉（度）', 'Twist (degrees)'), min: -360, max: 360, step: 5, usual: 0 },
    { key: 'bulge', group: 'bend', label: t('鼓起／凹進', 'Bulge'), min: -1, max: 1, step: .05, usual: 0 },
  ]
}

export function read(settings: JoinSettings, knob: Knob): number {
  const value = (knob.group ? settings[knob.group] : settings)?.[knob.key]
  return typeof value === 'number' ? value : knob.usual
}

export function turned(settings: JoinSettings, knob: Knob, value: number): JoinSettings {
  return knob.group ? { ...settings, [knob.group]: { ...settings[knob.group], [knob.key]: value } } : { ...settings, [knob.key]: value }
}

/** Another way of opening, with something to see from the start: pieces that go nowhere are no change. */
export function opened(settings: JoinSettings, open: string): JoinSettings {
  const next: JoinSettings = { ...settings, open }
  if (open !== 'pieces') delete next.pieces
  else next.pieces ??= { across: 6, down: 4, y: 1, each: .4 }
  if (open !== 'become') delete next.to
  if (!NEEDS_A_THING.includes(open)) delete next.of
  return next
}

/** Whether anything at all would be seen of it: a plain cut has none of this. */
export function seen(settings: JoinSettings): boolean {
  if ((settings.open ?? 'cut') !== 'cut') return true
  const bend = settings.bend ?? {}
  return Number(settings.zoom ?? 1) !== 1 || ['x', 'y', 'turn'].some((key) => Number(settings[key] ?? 0) !== 0) || ['wave', 'twist', 'bulge'].some((key) => Number(bend[key] ?? 0) !== 0)
}

export const joinChanged = (edit: JoinEdit) => JSON.stringify(edit.settings) !== JSON.stringify(edit.saved)

/** What is sent to be kept: everything as it stands, and the names of what is gone. */
export function joinDraft(edit: JoinEdit) {
  const gone = Object.keys(edit.saved).filter((key) => !(key in edit.settings))
  return { item_id: edit.from, ...edit.settings, ...(gone.length ? { take_off: gone } : {}) }
}

/** The frame of the film to look at, as a share of the join's time. */
export function joinFrame(edit: JoinEdit, fps: number, last: number): number {
  const seconds = Number(edit.settings.seconds ?? .6)
  return Math.max(0, Math.min(last, Math.round(edit.cut + (edit.at - .5) * seconds * .98 * fps)))
}
