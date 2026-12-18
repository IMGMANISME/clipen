import { t } from './i18n'
import type { EditAgentTimeline } from './api'
import { clips, clock } from './reviewModel'

/** A caption as it played over a shot before the shot was slipped, in timeline frames. */
export type ShotCaption = { id: string; start: number; end: number; text: string }

/** A shot saved with another part of its footage, remembered until an AI round has had the film after it.
 * The captions it carried are kept too: one whose speech left the shot is gone from the film afterwards. */
export type SlippedShot = { id: string; source_start: number; at: string; captions?: ShotCaption[] }

/** The captions playing over the frames start–end, recorded before a slip. */
export function captionsIn(timeline: EditAgentTimeline, start: number, end: number): ShotCaption[] {
  return timeline.tracks.filter((track) => track.track_id === 'agent-subtitles').flatMap((track) => track.items)
    .filter((item) => item.start_frame < end && start < item.start_frame + item.duration_frames)
    .map((item) => ({ id: item.item_id, start: item.start_frame, end: item.start_frame + item.duration_frames, text: item.text ?? '' }))
}
type Footage = Record<string, { source_start_seconds: number; source_end_seconds?: number }>

/**
 * The slipped shots still waiting for the AI: the shot is still in the film, still on the part it was slipped to
 * (going back in History undoes it), and no AI version has come since. The newest record of a shot wins.
 */
export function waitingSlips(records: SlippedShot[], timeline: EditAgentTimeline, footage: Footage | undefined, aiSince: string | null): SlippedShot[] {
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  const present = new Set(clips(timeline).map((item) => item.item_id))
  const newest = new Map<string, SlippedShot>()
  for (const record of records) {
    const earlier = newest.get(record.id)
    if (!earlier || Date.parse(earlier.at) < Date.parse(record.at)) newest.set(record.id, record)
  }
  return [...newest.values()].filter((record) => present.has(record.id)
    && (!aiSince || Date.parse(aiSince) < Date.parse(record.at))
    && footage?.[record.id] !== undefined
    && Math.abs(footage[record.id].source_start_seconds - record.source_start) < 1.5 / fps)
}

export type SlipFollowUp = {
  shots: { id: string; number: number; start: number; end: number }[]
  /** Captions, title cards and graphics that play during a slipped shot: they may no longer match its picture. */
  items: string[]
  /** Captions the slip took out because their speech left the shot; where they were stays marked. */
  gone: ShotCaption[]
}

/** What playing over the slipped shots may need a second look, and where those shots are. */
export function slipFollowUp(timeline: EditAgentTimeline, ids: string[], before: ShotCaption[] = []): SlipFollowUp {
  const all = clips(timeline)
  const shots = all.flatMap((item, index) => ids.includes(item.item_id)
    ? [{ id: item.item_id, number: index + 1, start: item.start_frame, end: item.start_frame + item.duration_frames }] : [])
  const items = timeline.tracks.filter((track) => track.kind === 'title' || track.kind === 'graphic')
    .flatMap((track) => track.items)
    .filter((item) => shots.some((shot) => item.start_frame < shot.end && shot.start < item.start_frame + item.duration_frames))
    .map((item) => item.item_id)
  const present = new Set(timeline.tracks.flatMap((track) => track.items).map((item) => item.item_id))
  const gone = [...new Map(before.filter((caption) => !present.has(caption.id)
    && shots.some((shot) => caption.start < shot.end && shot.start < caption.end)).map((caption) => [caption.id, caption])).values()]
    .sort((a, b) => a.start - b.start)
  return { shots, items, gone }
}

/** The request for the AI: redo only what plays over the slipped shots, and leave the rest of the film as it is. */
export function redoInstruction(timeline: EditAgentTimeline, follow: SlipFollowUp, footage: Footage | undefined): string {
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  const lines = follow.shots.map((shot, index) => {
    const source = footage?.[shot.id]
    const range = `${clock(shot.start / fps, true)}–${clock(shot.end / fps, true)}`
    const part = source ? t(`，現在用素材的 ${source.source_start_seconds.toFixed(1)}–${(source.source_end_seconds ?? source.source_start_seconds + (shot.end - shot.start) / fps).toFixed(1)} 秒`,
      `, now using ${source.source_start_seconds.toFixed(1)}–${(source.source_end_seconds ?? source.source_start_seconds + (shot.end - shot.start) / fps).toFixed(1)} s of its footage`) : ''
    return `${index + 1}. ${t(`鏡頭 ${shot.number}（${range}）換用了素材的另一段${part}。`, `Shot ${shot.number} (${range}) uses another part of its footage${part}.`)}`
  })
  return [
    t('我把下面的鏡頭換成同一段素材裡的另一段，鏡頭的位置和長度沒變。只重做這些鏡頭時間範圍內的東西；範圍外的字幕、字卡、畫面效果、鏡頭和配樂都保持原樣。',
      'I changed which part of the footage the shots below use; each shot kept its place and length. Redo only what plays during these shots; leave the captions, title cards, graphics, shots and music outside them as they are.'),
    ...lines,
    ...(follow.gone.length ? [t(`換片段時拿掉了 ${follow.gone.length} 句原本的字幕（${follow.gone.map((caption) => `「${caption.text}」`).join('、')}），因為那些話已不在新畫面裡；請依新畫面重新上這段的字幕。`,
      `Changing the part took out ${follow.gone.length} of the original ${follow.gone.length === 1 ? 'caption' : 'captions'} (${follow.gone.map((caption) => `“${caption.text}”`).join(', ')}) because that speech is no longer in the new picture; caption this stretch again from the new picture.`)] : []),
    t('在這些範圍內：字幕依換過的素材重新整理，只用素材裡實際說的話，沒有逐字稿的就先聽打；字卡和畫面效果確認內容還對得上新畫面，裁切、放大或追蹤的位置要對著新畫面的主體，對不上才改。不要再移動或修剪這些鏡頭。',
      'Within them: rebuild the captions from the new footage, using only what is actually said, and transcribe it first where there is no transcript; check that title cards and graphics still match the new picture and that any crop, zoom or tracking sits on the new subject, and change them only where they do not. Do not move or trim these shots again.'),
  ].join('\n')
}
