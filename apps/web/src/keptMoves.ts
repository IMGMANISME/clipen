import type { ElementMove } from './api'
import type { Stood } from './elementParts'

/** What a person changed of a film by hand and has not put into it yet, as it is kept on this computer. */
export type KeptMoves = { revisionId: string; moves: Record<string, ElementMove>; written: Record<string, string>; stood: Record<string, Stood> }
const key = (projectId: string, runId: string) => `clipen:moves:${projectId}:${runId}`

export function keptMoves(projectId: string, runId: string): KeptMoves | null {
  try {
    const kept = JSON.parse(localStorage.getItem(key(projectId, runId)) ?? 'null') as KeptMoves | null
    return kept && typeof kept.revisionId === 'string' && kept.moves && kept.written && kept.stood ? kept : null
  } catch { return null }
}
export function dropMoves(projectId: string, runId: string) {
  try { localStorage.removeItem(key(projectId, runId)) } catch { /* Then it is only on the page. */ }
}
export function keepMoves(projectId: string, runId: string, now: KeptMoves) {
  const ids = Object.keys(now.moves)
  if (!ids.length && !Object.values(now.written).some((words) => words.trim())) { dropMoves(projectId, runId); return }
  try {
    localStorage.setItem(key(projectId, runId), JSON.stringify({ ...now, stood: Object.fromEntries(ids.flatMap((id) => (now.stood[id] ? [[id, now.stood[id]]] : []))) }))
  } catch { /* Then it is only on the page. */ }
}
