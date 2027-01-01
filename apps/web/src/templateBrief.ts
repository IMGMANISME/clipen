import type { ProductionSkill, VideoTemplate } from './api'
import { t } from './i18n'

/**
 * The request to show after the template changes, or null to leave the field alone.
 *
 * Each template brings its own default request. Only a field still holding a default (or left empty)
 * follows the switch: words the person typed, or the brief they gave the project, are theirs and stay.
 * fallback is what the field shows without a template.
 */
export function briefAfterTemplateChange(
  current: string,
  templateId: string,
  templates: Pick<VideoTemplate, 'template_id' | 'default_brief'>[],
  fallback: string,
  generic: string,
): string | null {
  const defaults = new Set([generic, ...templates.map((template) => template.default_brief ?? '').filter(Boolean)])
  const text = current.trim()
  if (text && !defaults.has(text)) return null
  const wanted = templates.find((template) => template.template_id === templateId)?.default_brief || fallback
  return wanted === current ? null : wanted
}

/**
 * A style learnt from a film brings a request of its own, so the general one (which asks for transitions, titles and
 * motion) does not overrule it. Written as if it were a template, for briefAfterTemplateChange.
 */
export function learntStyleBriefs(skills: Pick<ProductionSkill, 'skill_id' | 'name'>[]): { template_id: string; name: string; default_brief: string }[] {
  return skills.filter((skill) => isLearntStyle(skill.skill_id)).map((skill) => ({ template_id: skill.skill_id, name: skill.name,
    default_brief: t(`照「${skill.name}」的剪法剪這批毛片。`, `Cut this footage the way “${skill.name}” is cut.`) }))
}
export const isLearntStyle = (skillId: string): boolean => skillId.startsWith('learnt-')
