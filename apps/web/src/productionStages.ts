import { t } from './i18n'
import type { EditAgentStatus } from './api'

/** What the server reports while the AI works: its recent moves, the steps of this production and the one reached. */
export type ProductionProgress = NonNullable<NonNullable<EditAgentStatus['production']>['progress']>

/** The production's steps, as the status line and the picture name them. */
export const STAGE_NAMES: Record<string, () => string> = {
  understand: () => t('讀懂需求', 'reading the brief'), sources: () => t('看素材', 'viewing the footage'), edit: () => t('剪輯', 'cutting'),
  graphics: () => t('畫面效果', 'effects'), music: () => t('配樂', 'music'), render: () => t('預覽', 'preview'), review: () => t('檢查', 'checks'),
}

export function elapsedLabel(started: string | null | undefined, now: number): string | null {
  const start = started ? new Date(started).getTime() : NaN
  if (Number.isNaN(start)) return null
  const seconds = Math.max(0, Math.floor((now - start) / 1000))
  const minutes = Math.floor(seconds / 60)
  if (minutes < 1) return t(`已進行 ${seconds} 秒`, `${seconds}s so far`)
  return minutes < 60 ? t(`已進行 ${minutes} 分 ${String(seconds % 60).padStart(2, '0')} 秒`, `${minutes}m ${String(seconds % 60).padStart(2, '0')}s so far`)
    : t(`已進行 ${Math.floor(minutes / 60)} 小時 ${minutes % 60} 分`, `${Math.floor(minutes / 60)}h ${minutes % 60}m so far`)
}

/** Which of the planned steps the AI is on, counted from 0, or -1 before the first; with the plan itself. */
export function stageOf(progress: ProductionProgress | null | undefined): { planned: string[]; step: number } {
  const planned = progress?.stages?.length ? progress.stages : Object.keys(STAGE_NAMES)
  const reached = typeof progress?.reached === 'number' ? progress.reached : -1
  return { planned, step: reached >= 0 ? Math.min(reached, planned.length - 1) : -1 }
}

/** The AI's latest move in words, unless it only says the work started. */
export function latestMove(progress: ProductionProgress | null | undefined): string | null {
  const label = progress?.activity.at(-1)?.label ?? null
  return label && !/開始製作|準備製作|started|getting ready/i.test(label) ? label : null
}
