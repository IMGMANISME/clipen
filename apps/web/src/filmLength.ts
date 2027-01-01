import { t } from './i18n'
import type { AspectRatio, ProductionSkill } from './api'

/** "45 秒", "2 分鐘", "1 分 30 秒": lengths in the words people use, always whole seconds. */
export function lengthText(seconds: number): string {
  const whole = Math.round(seconds)
  if (whole < 60) return t(`${whole} 秒`, `${whole} s`)
  const minutes = Math.floor(whole / 60)
  const rest = whole % 60
  return rest ? t(`${minutes} 分 ${rest} 秒`, `${minutes} min ${rest} s`) : t(`${minutes} 分鐘`, `${minutes} min`)
}

/** "45–60 秒", "2–4 分鐘". */
export function rangeText([low, high]: [number, number]): string {
  if (low === high) return lengthText(low)
  if (high < 60) return t(`${low}–${high} 秒`, `${low}–${high} s`)
  if (low % 60 === 0 && high % 60 === 0) return t(`${low / 60}–${high / 60} 分鐘`, `${low / 60}–${high / 60} min`)
  return `${lengthText(low)}–${lengthText(high)}`
}

/** How long the film runs when the length is left empty: the template's own range for this shape. */
export function autoLength(skills: ProductionSkill[], skillId: string, templateId: string, aspect: AspectRatio): [number, number] | null {
  const gallery = skills.find((skill) => skill.templates?.length)
  const template = templateId ? gallery?.templates?.find((item) => item.template_id === templateId) : undefined
  const skill = skills.find((item) => item.skill_id === skillId)
  const own = template?.skill?.duration_seconds?.[aspect]
  if (own) return own
  if (!template && skill?.default_duration_seconds) return [skill.default_duration_seconds, skill.default_duration_seconds]
  const fallback = (template ? gallery : skill ?? gallery)?.duration_seconds?.[aspect]
  return fallback ?? null
}

/** Quick lengths to pick from, in seconds. */
export const LENGTH_CHOICES = [20, 30, 45, 60, 90, 120, 180]
