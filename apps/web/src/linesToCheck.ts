import type { LineToCheck } from './api'
import { t } from './i18n'

/** Why a line has no caption yet, in the person's words. */
export function whyLeftOut(line: LineToCheck): string {
  if (line.why === 'two_ways') return t('聽了兩次，結果不一樣', 'Heard differently the second time')
  if (line.why === 'language') return t('不是中文、英文或日文', 'Not Chinese, English or Japanese')
  if (line.why === 'repeats') return t('聽到的字一直重複', 'The words keep repeating')
  if (line.why === 'no_sense') return t('放在片子裡讀不通', 'Makes no sense where it stands')
  return t('聽得不清楚', 'Not heard clearly')
}

// Lines the person said to leave without a caption, kept for this project in this browser.
const key = (projectId: string) => `clipen.lines-not-used.${projectId}`
export function skippedLines(projectId: string): string[] {
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(key(projectId)) ?? '[]')
    return Array.isArray(kept) ? kept.filter((id): id is string => typeof id === 'string') : []
  } catch { return [] }
}
export function rememberSkipped(projectId: string, ids: string[]) {
  try { localStorage.setItem(key(projectId), JSON.stringify(ids.slice(-500))) } catch { /* They only show again next time. */ }
}

/** The lines the person has settled, ready to go into the film: the words they left in each box, one line each. */
export function settledLines(lines: LineToCheck[], answers: Record<string, string | undefined>): Array<{ cue_id: string; text: string }> {
  return lines.flatMap((line) => {
    const text = answers[line.cue_id]?.replace(/\s+/g, ' ').trim()
    return text ? [{ cue_id: line.cue_id, text }] : []
  })
}
