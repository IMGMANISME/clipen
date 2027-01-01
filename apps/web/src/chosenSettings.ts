import type { AspectRatio } from './api'
import type { LengthReading, RequestReading } from './requestReading'

/**
 * What a new film is set to, from three sides: the person's request, what they chose in the settings, and the
 * template. A setting nobody chose follows the request. One they chose stays, and where the request says
 * something else they are asked once, before the film starts.
 */
export type Setting = 'length' | 'shape' | 'captions' | 'music'
export type Captions = 'none' | 'wanted' | 'free'
/** Who a value is from: the template or Clipen, the film being made again, or the person's own hand. */
export type By = 'default' | 'film' | 'hand'
/** Answers already given: what the request said and what was set when the person kept the setting. */
export type Kept = Partial<Record<Setting, string>>

export type Chosen = {
  /** Seconds as typed; empty leaves the length to the template and the AI. */
  length: { seconds: string; custom: boolean; by: By }
  shape: { value: AspectRatio; by: By; /** What it was until a template brought its own. */ before?: { value: AspectRatio; by: By } }
  /** Null while nobody has said; the control shows only where the request speaks of captions. */
  captions: Captions | null
  /** Captions of speech in another language stay as it is spoken, instead of the language of the request. */
  spoken?: boolean
  /** touched: the person took a song or a way to find one, or put music back or took it out themselves. */
  music: { touched: boolean; none: boolean }
  kept: Kept
}

export type Difference =
  | { setting: 'length'; words: string; written: number | null; set: number | null; key: string }
  | { setting: 'shape'; words: string; written: AspectRatio; set: AspectRatio; key: string }
  | { setting: 'music'; words: string; written: 'none' | 'wanted'; set: 'none' | 'wanted'; key: string }

export type Settled = {
  length: { seconds: string; custom: boolean; written: boolean }
  shape: { value: AspectRatio; written: boolean }
  captions: { value: Captions; written: boolean }
  music: { none: boolean; written: boolean }
  /** Still to be asked, in the order they are shown. */
  differences: Difference[]
  /** The words of the request the person set aside for their own setting: the AI must not follow them. */
  overruled: Array<{ setting: Setting; words: string }>
}

/** The lengths a person can press; any other one shows as their own number. */
type Quick = readonly number[]

function agrees(seconds: number | null, reading: LengthReading): boolean {
  if (seconds === null) return reading.fill === null
  return seconds >= reading.low && seconds <= reading.high
}

export function settle(reading: RequestReading, chosen: Chosen, quick: Quick): Settled {
  const differences: Difference[] = []
  const overruled: Settled['overruled'] = []
  const differ = (difference: Difference) => {
    if (chosen.kept[difference.setting] === difference.key) overruled.push({ setting: difference.setting, words: difference.words })
    else differences.push(difference)
  }

  let length: Settled['length'] = { seconds: chosen.length.seconds, custom: chosen.length.custom, written: false }
  const said = reading.length
  if (said && chosen.length.by === 'default') {
    if (said.fill !== null) length = { seconds: String(said.fill), custom: !quick.includes(said.fill), written: true }
    // A template's own length outside what the request allows gives way to it, and the AI decides within it.
    else if (length.seconds.trim() && !agrees(Math.round(Number(length.seconds)), said)) length = { seconds: '', custom: false, written: false }
  } else if (said) {
    const set = chosen.length.seconds.trim() === '' ? null : Math.round(Number(chosen.length.seconds))
    // A number still being typed, or one the field turns down, is not a choice yet.
    const usable = set === null || (Number.isFinite(set) && set >= 10 && set <= 1200)
    if (usable && !agrees(set, said)) differ({ setting: 'length', words: said.words, written: said.fill, set, key: `${said.low}-${said.high}|${set ?? 'auto'}` })
  }

  let shape: Settled['shape'] = { value: chosen.shape.value, written: false }
  if (reading.shape && chosen.shape.by === 'default') shape = { value: reading.shape.fits.includes(shape.value) ? shape.value : reading.shape.fill, written: true }
  else if (reading.shape && !reading.shape.fits.includes(shape.value)) {
    differ({ setting: 'shape', words: reading.shape.words, written: reading.shape.fill, set: shape.value, key: `${reading.shape.fill}|${shape.value}` })
  }

  // The captions control appears because of the request, so using it is already the answer.
  const captionsWritten: Captions = reading.captions ? reading.captions.wanted ? 'wanted' : 'none' : 'free'
  const captions = { value: chosen.captions ?? captionsWritten, written: chosen.captions === null && Boolean(reading.captions) }
  if (reading.captions && captions.value !== captionsWritten) overruled.push({ setting: 'captions', words: reading.captions.words })

  let music: Settled['music'] = { none: chosen.music.touched && chosen.music.none, written: false }
  if (reading.music && !chosen.music.touched) music = { none: !reading.music.wanted, written: !reading.music.wanted }
  else if (reading.music && reading.music.wanted === music.none) {
    const set = music.none ? 'none' : 'wanted', written = reading.music.wanted ? 'wanted' : 'none'
    differ({ setting: 'music', words: reading.music.words, written, set, key: `${written}|${set}` })
  }
  return { length, shape, captions, music, differences, overruled }
}

/** The part of a film's record that its settings are taken from. */
type FilmSettings = {
  target_duration_seconds?: number
  aspect_ratio?: AspectRatio
  captions?: 'none' | 'wanted'
  caption_language?: 'spoken'
  music_choice?: { mode: string } | null
  brief_overruled?: Array<{ setting: string; words: string }>
}

/**
 * The settings a film was made with, to make another from. A value its own request asked for goes on following
 * the request; any other was chosen, and a difference the person already settled for that film is not asked again.
 */
export function chosenFromFilm(film: FilmSettings, reading: RequestReading, quick: Quick): Chosen {
  const settled = (setting: Setting) => Boolean(film.brief_overruled?.some((row) => row.setting === setting))
  const target = film.target_duration_seconds
  const follows = target ? reading.length?.fill === target : !settled('length')
  const length: Chosen['length'] = follows ? { seconds: '', custom: false, by: 'default' }
    : { seconds: target ? String(target) : '', custom: Boolean(target && !quick.includes(target)), by: 'film' }
  const ratio = film.aspect_ratio ?? '16:9'
  // Landscape is where every form starts, so on its own it does not show that anyone chose it.
  const shape: Chosen['shape'] = { value: ratio, by: reading.shape ? reading.shape.fits.includes(ratio) ? 'default' : 'film' : ratio === '16:9' ? 'default' : 'film' }
  const none = film.music_choice?.mode === 'none', song = film.music_choice?.mode === 'user'
  const asked = reading.captions ? reading.captions.wanted ? 'wanted' : 'none' : undefined
  const captions: Captions | null = settled('captions') ? film.captions ?? 'free' : film.captions && film.captions !== asked ? film.captions : null
  const chosen: Chosen = { length, shape, captions, spoken: film.caption_language === 'spoken', music: { touched: song || (none ? reading.music?.wanted !== false : settled('music')), none }, kept: {} }
  for (const difference of settle(reading, chosen, quick).differences) if (settled(difference.setting)) chosen.kept[difference.setting] = difference.key
  return chosen
}

// ---- The person's own choices, kept until the film is started, so reopening Clipen does not hand them back.

export type StoredSetup = { length?: { seconds: string; custom: boolean }; shape?: AspectRatio; captions?: Captions; spoken?: boolean; kept?: Kept }

const key = (projectId: string) => `clipen:setup-choice:${projectId}`
const SHAPES: AspectRatio[] = ['16:9', '9:16', '1:1', '4:5']

export function storedSetup(projectId: string): StoredSetup {
  try {
    const stored = JSON.parse(localStorage.getItem(key(projectId)) ?? '{}') as StoredSetup | null
    if (!stored || typeof stored !== 'object') return {}
    return {
      ...(typeof stored.length?.seconds === 'string' ? { length: { seconds: stored.length.seconds, custom: Boolean(stored.length.custom) } } : {}),
      ...(stored.shape && SHAPES.includes(stored.shape) ? { shape: stored.shape } : {}),
      ...(stored.captions && ['none', 'wanted', 'free'].includes(stored.captions) ? { captions: stored.captions } : {}),
      ...(typeof stored.spoken === 'boolean' ? { spoken: stored.spoken } : {}),
      ...(stored.kept && typeof stored.kept === 'object' ? { kept: stored.kept } : {}),
    }
  } catch { return {} }
}

export function storeSetup(projectId: string, { length, shape, captions, spoken, kept }: Chosen) {
  const own: StoredSetup = {
    ...(length.by === 'hand' ? { length: { seconds: length.seconds, custom: length.custom } } : {}),
    ...(shape.by === 'hand' ? { shape: shape.value } : {}),
    ...(captions !== null ? { captions } : {}),
    ...(spoken !== undefined ? { spoken } : {}),
    ...(Object.keys(kept).length ? { kept } : {}),
  }
  try {
    if (Object.keys(own).length) localStorage.setItem(key(projectId), JSON.stringify(own))
    else localStorage.removeItem(key(projectId))
  } catch { /* It is chosen again next time. */ }
}

export function forgetSetup(projectId: string) {
  try { localStorage.removeItem(key(projectId)) } catch { /* Nothing to forget. */ }
}

/** Settings from a film or a template, with the person's own unfinished choices over them. */
export function withStored(chosen: Chosen, stored: StoredSetup): Chosen {
  return {
    ...chosen,
    ...(stored.length ? { length: { ...stored.length, by: 'hand' as const } } : {}),
    ...(stored.shape ? { shape: { value: stored.shape, by: 'hand' as const } } : {}),
    ...(stored.captions ? { captions: stored.captions } : {}),
    ...(stored.spoken !== undefined ? { spoken: stored.spoken } : {}),
    kept: { ...chosen.kept, ...stored.kept },
  }
}
