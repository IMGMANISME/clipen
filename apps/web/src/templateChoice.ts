import type { AspectRatio } from './api'

/** A template chosen on the home page, kept until the new project's first film is set up with it. */
export type TemplateChoice = { skillId: string; templateId: string; visualStyleId: string; fontStyleId: string; aspectRatio?: AspectRatio }

const key = (projectId: string) => `clipen:template-choice:${projectId}`

export function keepTemplateChoice(projectId: string, choice: TemplateChoice) {
  try { localStorage.setItem(key(projectId), JSON.stringify(choice)) } catch { /* The film setup falls back to its default template. */ }
}

export function storedTemplateChoice(projectId: string): TemplateChoice | null {
  try {
    const stored = localStorage.getItem(key(projectId))
    return stored ? JSON.parse(stored) as TemplateChoice : null
  } catch { return null }
}

export function forgetTemplateChoice(projectId: string) {
  try { localStorage.removeItem(key(projectId)) } catch { /* Nothing to forget. */ }
}
