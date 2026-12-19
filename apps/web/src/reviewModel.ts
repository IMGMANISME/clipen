import { english, intl, localized, plural, t } from './i18n'
import type { EditAgentTimeline, RefinementReference } from './api'
import { NOTES_HEADING, NOTES_HEADING_EN, overallInstruction } from './reviewDraft'

type Kind = RefinementReference['kind']
export const noteKinds: Array<[Kind, string]> = localized(() => [['change', t('要修改', 'Change')], ['remove', t('拿掉', 'Remove')], ['keep', t('這樣可以', 'Keep')], ['highlight', t('加強爆點', 'Play up')], ['location', t('地點補充', 'Place')], ['audio', t('聲音', 'Sound')], ['note', t('其他', 'Other')]])
export const kindLabel = localized(() => Object.fromEntries(noteKinds) as Record<Kind, string>)
// Only these say enough without a sentence.
export const selfExplained: Kind[] = ['remove', 'keep']
export const placeholders: Record<Kind, string> = localized(() => ({
  change: t('例如：這段字幕改成「第一次吃到」，晚一秒出現。', 'For example: change this caption to “first bite ever” and bring it in a second later.'),
  remove: t('可以不填；或補充原因，例如：直式畫面，和前後接不起來。', 'Optional. Or say why, for example: it is vertical and does not cut with the shots around it.'),
  keep: t('可以不填；例如：這段文字和時間都很好。', 'Optional. For example: the text and timing here are just right.'),
  highlight: t('例如：第一口之後的反應是笑點，請留鋪陳再強調。', 'For example: the reaction after the first bite is the joke; give it a build-up, then land it.'),
  location: t('例如：這裡是銀座的某某店，不是淺草。', 'For example: this is a shop in Ginza, not Asakusa.'),
  audio: t('例如：風聲太大，壓低原音，讓配樂接上；保留說話內容。', 'For example: the wind is loud. Turn the original sound down and let the music carry; keep what is said.'),
  note: t('補充只有你知道的拍攝背景或想法。', 'Anything only you know about the shot or what you had in mind.'),
}))

// The lines Clipen writes around review notes, in either language, so a version's title skips them.
const CLIPEN_LINES = ['請依下面的審片注記', '審片注記', 'Change the current film as the review notes', 'Review notes']
const quoted = (kind: string, text: string) => t(`${kind}「${text}」`, `${kind} “${text}”`)

type Target = { id: string; label: string; start: number; end: number; text?: boolean }

// What the confirm dialog says goes to the AI; one note on its own takes "goes".
export function handoffText(notes: number, words: boolean, name: string) {
  return t(`${notes ? `${notes} 筆注記${words ? '和你的說明' : ''}` : '你的說明'}會交給 ${name}，從現在的影片繼續改。現在這版會留在修改紀錄裡，隨時可以回來。`,
    `${notes ? `Your ${notes} ${plural(notes, 'note', 'notes')}${words ? ' and your words' : ''}` : 'Your words'} ${notes === 1 && !words ? 'goes' : 'go'} to ${name}, who carries on from the current film. This version stays in History; you can come back to it any time.`)
}

export function clock(seconds: number, precise = false) {
  const minutes = Math.floor(seconds / 60), rest = seconds - minutes * 60
  return `${minutes}:${precise ? rest.toFixed(1).padStart(4, '0') : String(Math.floor(rest)).padStart(2, '0')}`
}
/** When a version was made, the way people say it: 今天 17:52 (Today 17:52), 昨天 09:10, 11/3 21:40. */
export function when(iso: string, now = new Date()) {
  const at = new Date(iso)
  if (Number.isNaN(at.getTime())) return ''
  const time = at.toLocaleTimeString(intl, { hour: '2-digit', minute: '2-digit', hour12: false })
  const day = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
  const days = Math.round((day(now) - day(at)) / 86400000)
  return days === 0 ? t(`今天 ${time}`, `Today ${time}`) : days === 1 ? t(`昨天 ${time}`, `Yesterday ${time}`) : `${at.getMonth() + 1}/${at.getDate()} ${time}`
}
/** A token count people can read: 4,213 · 45.2 萬 · 1.7 億, or 4,213 · 452K · 170M in English. */
function tokens(count: number) {
  if (english) {
    if (count >= 1e6) return `${(count / 1e6).toFixed(count >= 1e8 ? 0 : 1)}M`
    if (count >= 1e4) return `${Math.round(count / 1e3)}K`
    return count.toLocaleString('en-US')
  }
  if (count >= 1e8) return `${(count / 1e8).toFixed(count >= 1e9 ? 0 : 1)} 億`
  if (count >= 1e4) return `${(count / 1e4).toFixed(count >= 1e6 ? 0 : 1)} 萬`
  return count.toLocaleString('en-US')
}
/** How long the AI worked: 45 秒 · 12 分 30 秒 · 1 小時 5 分. */
export function spent(seconds: number) {
  const s = Math.round(seconds), m = Math.floor(s / 60), h = Math.floor(m / 60)
  if (h) return t(`${h} 小時 ${m % 60} 分`, `${h}h ${m % 60}m`)
  if (m) return t(`${m} 分 ${s % 60} 秒`, `${m}m ${s % 60}s`)
  return t(`${s} 秒`, `${s}s`)
}
/** One line on what an AI request used, and the detail behind it. */
export function usageText(usage: { input_tokens: number; cached_input_tokens: number; output_tokens: number }) {
  return { short: t(`讀入 ${tokens(usage.input_tokens)} · 寫出 ${tokens(usage.output_tokens)} tokens`, `${tokens(usage.input_tokens)} in · ${tokens(usage.output_tokens)} out tokens`),
    detail: t(`讀入 ${tokens(usage.input_tokens)}（其中 ${tokens(usage.cached_input_tokens)} 來自快取）· 寫出 ${tokens(usage.output_tokens)} · 合計 ${tokens(usage.input_tokens + usage.output_tokens)}`,
      `${tokens(usage.input_tokens)} in (${tokens(usage.cached_input_tokens)} from cache) · ${tokens(usage.output_tokens)} out · ${tokens(usage.input_tokens + usage.output_tokens)} total`) }
}
/** One line saying what a version is: what was changed, by whom, or which moment it went back to. */
export function versionTitle(version: { kind: string; label: string; detail: string | null; changes?: string | null; restored_from?: string }) {
  if (version.kind === 'restore') return version.restored_from ? t(`回到${when(version.restored_from)} 的樣子`, `Back to ${when(version.restored_from)}`) : t('回到較早的樣子', 'Back to an earlier version')
  if (version.kind === 'manual') return version.changes || t('手動修改', 'Your edit')
  // The request a person typed, not the lines Clipen adds around review notes.
  const lines = version.detail?.split('\n').map((line) => line.trim()).filter(Boolean) ?? []
  const request = lines.find((line) => !CLIPEN_LINES.some((start) => line.startsWith(start)) && !/^\d+\.\s/.test(line))
  const notes = lines.filter((line) => /^\d+\.\s/.test(line)).length
  const who = (version.label ?? 'AI').replace(/完成$| finished$/, '')
  if (request) return t(`${who}：「${request.length > 36 ? `${request.slice(0, 36)}…` : request}」`, `${who}: “${request.length > 48 ? `${request.slice(0, 48)}…` : request}”`)
  return notes ? t(`${who}：依 ${notes} 筆審片注記修改`, `${who}: ${notes} review ${plural(notes, 'note', 'notes')}`) : version.label
}
export function parseClock(value: string) {
  const parts = value.trim().split(':')
  if (!parts.length || parts.length > 2 || parts.some((part) => !/^\d+(\.\d+)?$/.test(part))) return NaN
  return parts.length === 2 ? Number(parts[0]) * 60 + Number(parts[1]) : Number(parts[0])
}
export function clips(timeline: EditAgentTimeline) { return timeline.tracks.filter((track) => track.kind === 'video').flatMap((track) => track.items) }
function trackName(trackId: string | undefined) { return trackId === 'agent-subtitles' ? t('字幕', 'Caption') : trackId?.startsWith('program-components') ? t('畫面效果', 'Graphic') : t('文字', 'Text') }
/** Everything on screen at `frame`: the shot first, then captions and components. */
export function targetsAt(timeline: EditAgentTimeline, frame: number): Target[] {
  const shots = clips(timeline)
  const shot = shots.findIndex((item) => item.start_frame <= frame && frame < item.start_frame + item.duration_frames)
  const result: Target[] = shot < 0 ? [] : [{ id: shots[shot].item_id, label: t(`鏡頭 ${shot + 1}（畫面）`, `Shot ${shot + 1} (picture)`), start: shots[shot].start_frame, end: shots[shot].start_frame + shots[shot].duration_frames }]
  for (const track of timeline.tracks) {
    if (track.kind === 'video' || track.kind === 'audio') continue
    for (const item of track.items) {
      if (!item.text || item.start_frame > frame || frame >= item.start_frame + item.duration_frames) continue
      const text = item.text.replace(/\s+/g, ' ')
      result.push({ id: item.item_id, label: quoted(trackName(track.track_id), text.length > 24 ? `${text.slice(0, 24)}…` : text), start: item.start_frame, end: item.start_frame + item.duration_frames, text: true })
    }
  }
  return result
}
/** How a note reads to a person, and to the AI in the request text. */
export function describeNote(item: RefinementReference, timeline: EditAgentTimeline) {
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  const range = item.current_range
  const shot = clips(timeline).findIndex((clip) => clip.item_id === range?.item_id)
  const at = range ? (range.at_frame ?? range.start_frame) / fps : null
  const time = at === null ? t('位置已變動', 'moved') : item.explicit_range && range ? `${clock(at)}–${clock((range.start_frame + range.duration_frames) / fps)}` : clock(at)
  const target = item.element_id && item.element_text ? quoted(trackName(item.element_track), item.element_text.replace(/\s+/g, ' ')) : shot >= 0 ? t(`鏡頭 ${shot + 1}`, `Shot ${shot + 1}`) : t('這個畫面', 'This frame')
  const sound = item.kind === 'audio' && item.source_gain_db !== undefined
    ? t(`（原音 ${item.source_gain_db} dB${item.fill_music ? '，配樂補滿' : ''}）`, ` (original sound ${item.source_gain_db} dB${item.fill_music ? ', music fills in' : ''})`) : ''
  return { at, time, target, line: t(`${time} ${kindLabel[item.kind]}：${target}。${item.note}${sound}`, `${time} ${kindLabel[item.kind]}: ${target}. ${item.note}${sound}`) }
}
export function composePrompt(instruction: string, items: RefinementReference[], timeline: EditAgentTimeline) {
  const lines = [...items].map((item) => describeNote(item, timeline)).sort((a, b) => (a.at ?? Infinity) - (b.at ?? Infinity)).map((note, index) => `${index + 1}. ${note.line}`)
  const overall = overallInstruction(instruction) || (lines.length ? t('請依下面的審片注記修改目前影片，其他部分保留。', 'Change the current film as the review notes below say; keep everything else.') : '')
  return lines.length ? `${overall}\n\n${t(NOTES_HEADING, NOTES_HEADING_EN)}\n${lines.join('\n')}` : overall
}
