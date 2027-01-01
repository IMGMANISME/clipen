import { t } from './i18n'
import type { EditAgentStatus } from './api'

/** What the server reports while the AI works: its recent moves, the steps of this production and the one reached. */
export type ProductionProgress = NonNullable<NonNullable<EditAgentStatus['production']>['progress']>

/** What stands by itself or opens a line begins with a capital, where the language has them; the names below also stand within one. */
export const opening = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1)

/** The production's steps, as the status line and the picture name them. */
export const STAGE_NAMES: Record<string, () => string> = {
  understand: () => t('讀懂需求', 'reading the brief'), sources: () => t('看素材', 'viewing the footage'), music: () => t('配樂', 'music'),
  edit: () => t('剪輯', 'cutting'), graphics: () => t('畫面效果', 'effects'), render: () => t('預覽', 'preview'), review: () => t('檢查', 'checks'),
  // A film that one AI makes from beginning to end.
  // A change of a film that is there: nothing is cut anew.
  look: () => t('看要改的地方', 'looking at what is to change'), change: () => t('改片', 'changing the film'), check: () => t('檢查改過的地方', 'checking the changes'),
  measure: () => t('看毛片', 'viewing the footage'), cut: () => t('剪片', 'cutting the film'), make: () => t('算成品', 'making the finished film'),
}

const PLANNED = ['understand', 'sources', 'music', 'edit', 'graphics', 'render', 'review']

/** What Clipen itself is doing while no AI is at work, and how far it is. */
export function ownWork(progress: ProductionProgress | null | undefined): { title: string; detail: string } | null {
  const work = progress?.own_work
  if (!work) return null
  const percent = work.of ? Math.floor(100 * work.done / work.of) : 0
  return { title: t('AI 剪好了，現在就能看', 'The AI is done; you can watch the film now'), detail: t(`背景算到 ${percent}%`, `${percent}% made in the background`) }
}

/** Whether the AI changes a film that is there, which stays on the page to be watched meanwhile. */
export const changesFilm = (progress: ProductionProgress | null | undefined) => progress?.stages?.[0] === 'look'

export function elapsedLabel(started: string | null | undefined, now: number): string | null {
  const start = started ? new Date(started).getTime() : NaN
  if (Number.isNaN(start)) return null
  const seconds = Math.max(0, Math.floor((now - start) / 1000)), two = (n: number) => String(n).padStart(2, '0')
  const hours = Math.floor(seconds / 3600), minutes = Math.floor(seconds / 60) % 60
  return hours ? `${hours}:${two(minutes)}:${two(seconds % 60)}` : `${minutes}:${two(seconds % 60)}`
}

/** Which of the planned steps the AI is at now, and the furthest it has been to, counted from 0 (-1 before the first);
 * with the plan itself. One AI goes back and forth between the steps, so the two often differ. */
export function stageOf(progress: ProductionProgress | null | undefined): { planned: string[]; step: number; reached: number } {
  const planned = progress?.stages?.length ? progress.stages : PLANNED
  const within = (value: number) => value >= 0 ? Math.min(value, planned.length - 1) : -1
  const reached = within(typeof progress?.reached === 'number' ? progress.reached : -1)
  return { planned, reached, step: typeof progress?.now === 'number' ? within(progress.now) : reached }
}

/** How the bar shows one step: where the AI is, where it has been, or still ahead. */
export function stepClass(index: number, step: number, reached: number): string {
  return index === step ? 'is-now' : index <= reached ? 'is-done' : ''
}

/** The AI's latest move in words, unless it only says the work started. */
export function latestMove(progress: ProductionProgress | null | undefined): string | null {
  const label = progress?.activity.at(-1)?.label ?? null
  return label && !/開始製作|準備製作|started|getting ready/i.test(label) ? label : null
}

const SETTLES_WITHIN_MS = 10 * 60_000
/** Between a preview being there and its check beginning. */
const CHECK_BEGINS_WITHIN_MS = 15_000
/** The one check that waits for a preview, not for a change to the film: Clipen passes it by itself. */
const WAITS_FOR_PREVIEW = 'mix_review_required'

/** A film the AI finished cutting, whose preview Clipen makes and checks without it: `making` while the preview is
 * made, `checking` while the made one is measured, `not_made` once it failed or was stopped, null when something in the film itself is left to mend. */
export function finishingAlone(status: EditAgentStatus, now: number): 'making' | 'checking' | 'not_made' | null {
  const run = status.latest_run, production = status.production
  if (!production || run?.state !== 'failed' || run.error_code !== 'delivery_blocked') return null
  if (production.checking) return 'checking'
  const issues = production.validation?.issues ?? []
  if (!issues.length || issues.some((issue) => issue.code !== WAITS_FOR_PREVIEW)) return null
  const preview = production.preview?.revision_id === production.draft.revision_id ? production.preview : null
  if (preview && ['failed', 'cancelled'].includes(preview.state)) return 'not_made'
  if (preview?.state === 'succeeded') return now - new Date(preview.completed_at ?? 0).getTime() < CHECK_BEGINS_WITHIN_MS ? 'checking' : null
  return 'making'
}

/** Why a preview was not made and what to do, for the reasons a person can do something about. */
export function previewProblem(code: string | null | undefined): string {
  if (code === 'disk_full') return t('磁碟空間不足，釋出空間後再試一次。', 'The disk is full. Free some space and try again.')
  if (code && /^(media_|root_|finishing_library_offline)/.test(code)) return t('有檔案無法讀取，請確認磁碟已連接。', 'Some files cannot be read. Check that the disk is connected.')
  if (code === 'finishing_asset_missing') return t('配樂檔不見了，請重選。', 'The music file is gone. Choose again.')
  if (code === 'sound_mix_failed') return t('配樂混不進去，再試一次或換一首。', 'The music could not be mixed in. Try again or change the song.')
  return t('請再試一次。', 'Try again.')
}

/** Whether Clipen may still be measuring a draft held back at delivery, whose preview has just been made: it can pass
 * the draft without the AI, a while after the preview already plays. */
export function settlesSoon(status: EditAgentStatus, now: number): boolean {
  const run = status.latest_run, preview = status.production?.preview
  if (run?.state !== 'failed' || run.error_code !== 'delivery_blocked' || preview?.state !== 'succeeded' || !preview.completed_at) return false
  return now - new Date(preview.completed_at).getTime() < SETTLES_WITHIN_MS
}

/** Whether the bar above the film has something to say though there is a film to look at: work in progress, a problem, or a
    film that was stopped with only Clipen's own work left, which goes on from there. */
export function needsTheBar(state: string | undefined, onlyToBeMade: boolean | undefined): boolean {
  return ['queued', 'running', 'failed', 'interrupted'].includes(state ?? '') || (state === 'cancelled' && onlyToBeMade === true)
}
