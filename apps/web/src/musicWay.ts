/** How the person wants a new film's music found, and the song they took, kept until that film is started. */
export type MusicWay = 'find' | 'footage' | 'upload' | 'earlier'
/** none: the person said themselves whether the film has music at all; without it the request may say so. */
type Kept = { way?: MusicWay; musicId?: string; none?: boolean }

const key = (projectId: string) => `clipen:music-choice:${projectId}`

export function keptMusicChoice(projectId: string): Kept {
  try {
    const kept = JSON.parse(localStorage.getItem(key(projectId)) ?? '{}') as Kept | null
    return kept && typeof kept === 'object' ? kept : {}
  } catch { return {} }
}

/** An undefined value takes that part back: the AI chooses, or the way follows the song in use. */
export function keepMusicChoice(projectId: string, change: Kept) {
  const next = { ...keptMusicChoice(projectId), ...change }
  try {
    if (next.way || next.musicId || next.none !== undefined) localStorage.setItem(key(projectId), JSON.stringify(next))
    else localStorage.removeItem(key(projectId))
  } catch { /* It is asked again next time. */ }
}

export function forgetMusicChoice(projectId: string) {
  try { localStorage.removeItem(key(projectId)) } catch { /* Nothing to forget. */ }
}
