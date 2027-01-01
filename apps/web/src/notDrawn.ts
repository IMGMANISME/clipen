/** Which graphics of a project the person was already told are missing from its film: the same ones are not told again. */
const key = (projectId: string) => `clipen:not-drawn:${projectId}`

export function lacksReadOf(projectId: string): string { try { return localStorage.getItem(key(projectId)) ?? '' } catch { return '' } }

export function keepLacksRead(projectId: string, lacks: string) { try { localStorage.setItem(key(projectId), lacks) } catch { /* Told again next time; harmless. */ } }

/** What is still to be told: nothing when each of these graphics was told before, also after some were taken out. */
export function untold<T extends { key: string }>(lacks: T | null | undefined, read: string): T | null {
  const known = new Set(read.split(','))
  return lacks && lacks.key.split(',').some((id) => !known.has(id)) ? lacks : null
}
