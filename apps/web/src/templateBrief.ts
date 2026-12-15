import type { VideoTemplate } from './api'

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
